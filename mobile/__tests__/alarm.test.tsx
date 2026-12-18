import React from 'react';
import ReactTestRenderer, { act } from 'react-test-renderer';
import {
  AlarmController,
  AlarmState,
  BRIEFING_WAIT_MS,
  OFFLINE_GREETING,
} from '../src/alarm/AlarmController';
import { clockText } from '../src/alarm/clock';
import type { ActiveAlarm, NativeAlarm } from '../src/alarm/nativeAlarm';
import type { BrainConnection } from '../src/connection/BrainConnection';
import type { MediaAutoplay, OpenResult } from '../src/executor/MediaAutoplay';
import { AlarmScreen } from '../src/ui/AlarmScreen';

class FakeConnection {
  sent: Record<string, any>[] = [];
  up = true;
  messages: ((m: any) => void)[] = [];
  states: ((s: string) => void)[] = [];
  send(message: Record<string, any>) {
    if (!this.up) {
      return false;
    }
    this.sent.push(message);
    return true;
  }
  onMessage(l: (m: any) => void) {
    this.messages.push(l);
    return () => undefined;
  }
  onState(l: (s: string) => void) {
    this.states.push(l);
    return () => undefined;
  }
  emit(m: Record<string, unknown>) {
    this.messages.forEach(l => l(m));
  }
  connect() {
    this.up = true;
    this.states.forEach(l => l('connected'));
  }
}

class FakeNative implements NativeAlarm {
  calls: string[] = [];
  schedule: string | null = null;
  packs: string[] = [];
  ringing: ActiveAlarm | null = null;
  where: { latitude: number; longitude: number; city?: string } | null = null;
  async setSchedule(json: string) {
    this.schedule = json;
  }
  async storePack(json: string) {
    this.packs.push(json);
  }
  async active() {
    return this.ringing;
  }
  async silence() {
    this.calls.push('silence');
  }
  async dismiss() {
    this.calls.push('dismiss');
    this.ringing = null;
  }
  async bringToFront() {
    this.calls.push('front');
  }
  async release() {
    this.calls.push('release');
  }
  async location() {
    return this.where;
  }
  async requestLocationPermission() {
    return true;
  }
}

class FakeMedia implements MediaAutoplay {
  opened: string[] = [];
  answer: OpenResult = { opened: true, autoplay: true };
  async openAndPlay(url: string) {
    this.opened.push(url);
    return this.answer;
  }
}

function setup() {
  const connection = new FakeConnection();
  const native = new FakeNative();
  const media = new FakeMedia();
  const spoken: string[] = [];
  const tts = {
    speak: (t: string) => spoken.push(t),
    stop: () => spoken.push('<stop>'),
  };
  const timers: { fn: () => void; ms: number; id: number }[] = [];
  const clock = {
    set: (fn: () => void, ms: number) => {
      timers.push({ fn, ms, id: timers.length });
      return timers.length - 1;
    },
    clear: (id: unknown) => {
      timers[id as number] = { fn: () => undefined, ms: 0, id: id as number };
    },
  };
  const controller = new AlarmController(
    connection as unknown as BrainConnection,
    native,
    tts,
    media,
    clock,
  );
  const states: AlarmState[] = [];
  controller.subscribe(s => states.push(s));
  controller.start();
  return { connection, native, media, spoken, timers, controller, states };
}

const flush = () => new Promise<void>(resolve => setImmediate(resolve));

describe('AlarmController', () => {
  it('keeps the phone alarm in step with the schedule and the packs', async () => {
    const { connection, native } = setup();
    connection.emit({
      type: 'alarm.schedule',
      timezone: 'America/Sao_Paulo',
      alarms: [
        { id: 'a1', time: '07:00', days: [0], label: '', enabled: true },
      ],
    });
    connection.emit({ type: 'alarm.pack', alarm_id: 'a1', phrases: ['oi'] });
    await flush();
    expect(JSON.parse(native.schedule as string).alarms[0].id).toBe('a1');
    expect(JSON.parse(native.schedule as string).timezone).toBe(
      'America/Sao_Paulo',
    );
    expect(JSON.parse(native.packs[0]).phrases).toEqual(['oi']);
  });

  it('syncs on connect and then adds the coarse position', async () => {
    const { connection, native } = setup();
    native.where = { latitude: -8.05, longitude: -34.9, city: 'Recife' };
    connection.connect();
    await flush();
    // the schedule is asked for at once; the position follows in a second sync
    expect(connection.sent).toEqual([
      { type: 'alarm.sync' },
      {
        type: 'alarm.sync',
        location: { latitude: -8.05, longitude: -34.9, city: 'Recife' },
      },
    ]);
  });

  it('syncs without a position when there is none', async () => {
    const { connection } = setup();
    connection.connect();
    await flush();
    expect(connection.sent).toEqual([{ type: 'alarm.sync' }]);
  });

  it('shows the ringing alarm and plays the brain song, keeping the ringtone if it fails', async () => {
    const { native, media, controller } = setup();
    native.ringing = { alarmId: 'a1', trackUrl: 'https://music.youtube.com/x' };
    await controller.refresh();
    expect(controller.getState()).toMatchObject({
      phase: 'ringing',
      alarmId: 'a1',
    });
    expect(media.opened).toEqual(['https://music.youtube.com/x']);
    expect(native.calls).toEqual(['silence', 'front']);

    // the same alarm does not reopen the music when the app comes forward again
    await controller.refresh();
    expect(media.opened).toHaveLength(1);
  });

  it('never opens a link that is not a music link', async () => {
    const { native, media, controller } = setup();
    for (const url of [
      'file:///etc/passwd',
      'http://192.168.0.1/x',
      'https://evil.example/x',
      'intent://x',
    ]) {
      native.ringing = { alarmId: url, trackUrl: url };
      await controller.refresh();
    }
    expect(media.opened).toEqual([]);
    expect(native.calls).toEqual([]); // the ringtone was not silenced
  });

  it('does not say the greeting twice when the block arrives late', async () => {
    const { connection, native, spoken, timers, controller } = setup();
    native.ringing = { alarmId: 'a1' };
    await controller.refresh();
    await controller.dismiss();
    timers.find(t => t.ms === BRIEFING_WAIT_MS)?.fn();
    connection.emit({
      type: 'alarm.briefing',
      alarm_id: 'a1',
      topics: [
        { id: 'greeting', title: 'x', text: 'Bom dia, Petrus!', ok: true },
      ],
    });
    expect(spoken).toEqual(['Bom dia!', '<stop>', 'Bom dia, Petrus!']);
  });

  it('keeps the ringtone when the music does not start', async () => {
    const { native, media, controller } = setup();
    media.answer = { opened: true, autoplay: false };
    native.ringing = { alarmId: 'a1', trackUrl: 'https://music.youtube.com/x' };
    await controller.refresh();
    expect(native.calls).toEqual(['front']); // never 'silence'
  });

  it('turns off, tells the brain and says the morning block in order', async () => {
    const { connection, native, spoken, controller } = setup();
    native.ringing = { alarmId: 'a1' };
    await controller.refresh();
    await controller.dismiss();
    expect(native.calls).toContain('dismiss');
    expect(connection.sent).toContainEqual({
      type: 'alarm.dismissed',
      alarm_id: 'a1',
    });
    expect(controller.getState().phase).toBe('briefing');

    connection.emit({
      type: 'alarm.briefing',
      alarm_id: 'a1',
      topics: [
        {
          id: 'greeting',
          title: 'Cumprimento',
          text: 'Bom dia, Petrus!',
          ok: true,
        },
        { id: 'weather', title: 'Previsão do tempo', text: 'Sol.', ok: true },
      ],
    });
    expect(spoken).toEqual(['Bom dia, Petrus!', 'Sol.']);
    expect(controller.getState().topics.map(t => t.id)).toEqual([
      'greeting',
      'weather',
    ]);
    controller.close();
    expect(native.calls).toContain('release'); // the lock-screen flags are given back
    expect(controller.getState().phase).toBe('idle');
    expect(spoken.at(-1)).toBe('<stop>');
  });

  it('says good morning by itself when the brain does not answer', async () => {
    const { native, spoken, timers, controller } = setup();
    native.ringing = { alarmId: 'a1' };
    await controller.refresh();
    await controller.dismiss();
    const wait = timers.find(t => t.ms === BRIEFING_WAIT_MS);
    expect(wait).toBeDefined();
    wait?.fn();
    expect(spoken).toEqual([OFFLINE_GREETING.text]);
  });

  it('tells the brain later when it was turned off offline', async () => {
    const { connection, native, controller } = setup();
    connection.up = false;
    native.ringing = { alarmId: 'a1' };
    await controller.refresh();
    await controller.dismiss();
    expect(connection.sent).toEqual([]);
    connection.connect();
    await flush();
    expect(connection.sent[0]).toEqual({
      type: 'alarm.dismissed',
      alarm_id: 'a1',
    });
  });

  it('ignores a briefing nobody is waiting for and a dismiss with nothing ringing', async () => {
    const { connection, spoken, controller } = setup();
    await controller.dismiss();
    connection.emit({
      type: 'alarm.briefing',
      alarm_id: 'a1',
      topics: [{ id: 'x', title: 'x', text: 'tarde', ok: true }],
    });
    expect(spoken).toEqual([]);
    expect(controller.getState().phase).toBe('idle');
  });
});

describe('AlarmScreen', () => {
  const ringing: AlarmState = { phase: 'ringing', alarmId: 'a1', topics: [] };

  it('shows the big clock and one button with an icon and no words', () => {
    const onDismiss = jest.fn();
    let tree!: ReactTestRenderer.ReactTestRenderer;
    act(() => {
      tree = ReactTestRenderer.create(
        <AlarmScreen
          state={ringing}
          onDismiss={onDismiss}
          onClose={() => undefined}
          now={() => new Date(2026, 11, 19, 7, 5)}
        />,
      );
    });
    const clock = tree.root.findByProps({ testID: 'alarm-clock' });
    expect(clock.props.children).toBe('07:05');
    const button = tree.root.findByProps({ testID: 'alarm-dismiss' });
    expect(button.props.accessibilityLabel).toBe('Desligar alarme');
    expect(
      tree.root.findAllByProps({ testID: 'alarm-icon' }).length,
    ).toBeGreaterThan(0);
    act(() => button.props.onPress());
    expect(onDismiss).toHaveBeenCalled();
    act(() => tree.unmount());
  });

  it('shows the morning block after turning off', () => {
    const state: AlarmState = {
      phase: 'briefing',
      alarmId: 'a1',
      topics: [
        { id: 'weather', title: 'Previsão do tempo', text: 'Sol.', ok: true },
      ],
    };
    const onClose = jest.fn();
    let tree!: ReactTestRenderer.ReactTestRenderer;
    act(() => {
      tree = ReactTestRenderer.create(
        <AlarmScreen
          state={state}
          onDismiss={() => undefined}
          onClose={onClose}
        />,
      );
    });
    expect(tree.root.findByProps({ testID: 'alarm-briefing' })).toBeTruthy();
    act(() => tree.root.findByProps({ testID: 'alarm-close' }).props.onPress());
    expect(onClose).toHaveBeenCalled();
    act(() => tree.unmount());
  });
});

it('formats the clock with two digits', () => {
  expect(clockText(new Date(2026, 0, 1, 6, 3))).toBe('06:03');
});
