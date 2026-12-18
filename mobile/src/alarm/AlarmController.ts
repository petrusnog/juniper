import type { BrainConnection } from '../connection/BrainConnection';
import type { DeviceTts } from '../voice/devices';
import type { MediaAutoplay } from '../executor/MediaAutoplay';
import { checkUrl } from '../executor/urlPolicy';
import { isType } from '../protocol';
import type { NativeAlarm } from './nativeAlarm';

export interface BriefingTopic {
  id: string;
  title: string;
  text: string;
  ok: boolean;
}

export type AlarmPhase = 'idle' | 'ringing' | 'briefing';

export interface AlarmState {
  phase: AlarmPhase;
  alarmId: string | null;
  topics: BriefingTopic[];
}

/** When the brain does not answer after the alarm is turned off, she still says good morning. */
export const OFFLINE_GREETING: BriefingTopic = {
  id: 'greeting',
  title: 'Cumprimento',
  text: 'Bom dia!',
  ok: true,
};
/** Longer than the brain's own limits for the block: a late block must not repeat the greeting. */
export const BRIEFING_WAIT_MS = 45000;

/** Only YouTube (Music) links: the brain builds them from a video id, nothing else is a song. */
export function isMusicHost(url: string): boolean {
  const host = /^https?:\/\/([^/:?#]+)/i.exec(url)?.[1]?.toLowerCase() ?? '';
  return (
    host === 'music.youtube.com' ||
    host === 'youtube.com' ||
    host === 'www.youtube.com'
  );
}

const IDLE: AlarmState = { phase: 'idle', alarmId: null, topics: [] };

type Timers = {
  set: (fn: () => void, ms: number) => unknown;
  clear: (handle: unknown) => void;
};

const realTimers: Timers = {
  set: (fn, ms) => setTimeout(fn, ms),
  clear: handle => clearTimeout(handle as ReturnType<typeof setTimeout>),
};

/**
 * The alarm on the phone's side (ADR-040): keeps the Android alarm in step with the brain's
 * schedule, shows the ringing alarm, and after it is turned off says the morning block. It
 * decides nothing about *what* to say: the brain sends it.
 */
export class AlarmController {
  private state: AlarmState = IDLE;
  private listeners = new Set<(state: AlarmState) => void>();
  private offs: (() => void)[] = [];
  private waiting: unknown = null;
  private unsent: string | null = null; // dismissed while offline: told at the next connection
  private musicFor: string | null = null;

  constructor(
    private connection: BrainConnection,
    private native: NativeAlarm,
    private tts: Pick<DeviceTts, 'speak' | 'stop'>,
    private media: MediaAutoplay,
    private timers: Timers = realTimers,
  ) {}

  start(): void {
    this.offs.push(
      this.connection.onMessage(message => this.onMessage(message)),
      this.connection.onState(state => {
        if (state === 'connected') {
          this.onConnected().catch(() => undefined);
        }
      }),
    );
    this.refresh().catch(() => undefined);
  }

  stop(): void {
    this.offs.forEach(off => off());
    this.offs = [];
    this.cancelWait();
  }

  getState(): AlarmState {
    return this.state;
  }

  subscribe(listener: (state: AlarmState) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private set(next: AlarmState): void {
    this.state = next;
    this.listeners.forEach(listener => listener(next));
  }

  /** Asks the phone whether an alarm is ringing (on start and whenever the app comes forward). */
  async refresh(): Promise<void> {
    if (this.state.phase === 'briefing') {
      return;
    }
    const active = await this.native.active();
    if (active === null) {
      if (this.state.phase === 'ringing') {
        this.set(IDLE);
      }
      return;
    }
    if (
      this.state.phase !== 'ringing' ||
      this.state.alarmId !== active.alarmId
    ) {
      this.set({ phase: 'ringing', alarmId: active.alarmId, topics: [] });
    }
    if (active.trackUrl && this.musicFor !== active.alarmId) {
      this.musicFor = active.alarmId;
      await this.playMusic(active.trackUrl);
    }
  }

  /** The brain's song: if it really plays, the fallback ringtone is not needed any more. */
  private async playMusic(url: string): Promise<void> {
    // The same URL policy as the chat's open_url (ADR-014): the app never trusts the brain here.
    const checked = checkUrl(url);
    if (!checked.ok || checked.url === undefined || !isMusicHost(checked.url)) {
      return; // the ringtone goes on
    }
    try {
      const result = await this.media.openAndPlay(checked.url);
      if (result.opened && result.autoplay === true) {
        await this.native.silence();
      }
    } catch {
      // the ringtone goes on: an alarm never stays silent because the music failed
    }
    await this.native.bringToFront().catch(() => undefined);
  }

  private async onConnected(): Promise<void> {
    if (this.unsent !== null) {
      const id = this.unsent;
      if (this.connection.send({ type: 'alarm.dismissed', alarm_id: id })) {
        this.unsent = null;
      }
    }
    // The schedule and the packs first: they must never wait for a permission dialog.
    this.connection.send({ type: 'alarm.sync' });
    const granted = await this.native
      .requestLocationPermission()
      .catch(() => false);
    const location = granted
      ? await this.native.location().catch(() => null)
      : null;
    if (location) {
      this.connection.send({ type: 'alarm.sync', location });
    }
  }

  private onMessage(message: { type: string }): void {
    if (isType(message, 'alarm.schedule')) {
      this.native
        .setSchedule(
          JSON.stringify({
            timezone: message.timezone,
            alarms: message.alarms ?? [],
          }),
        )
        .catch(() => undefined);
    } else if (isType(message, 'alarm.pack')) {
      this.native.storePack(JSON.stringify(message)).catch(() => undefined);
    } else if (isType(message, 'alarm.briefing')) {
      this.say(
        (message.topics ?? []).map(t => ({
          id: t.id,
          title: t.title,
          text: t.text,
          ok: t.ok ?? true,
        })),
      );
    }
  }

  /** The round button: stop the sound, tell the brain and wait for the morning block. */
  async dismiss(): Promise<void> {
    const id = this.state.alarmId;
    if (this.state.phase !== 'ringing' || id === null) {
      return;
    }
    await this.native.dismiss().catch(() => undefined);
    this.set({ phase: 'briefing', alarmId: id, topics: [] });
    const sent = this.connection.send({
      type: 'alarm.dismissed',
      alarm_id: id,
    });
    if (!sent) {
      this.unsent = id;
    }
    this.cancelWait();
    this.waiting = this.timers.set(() => {
      this.waiting = null;
      if (this.state.phase === 'briefing' && this.state.topics.length === 0) {
        this.say([OFFLINE_GREETING]);
      }
    }, BRIEFING_WAIT_MS);
  }

  private say(topics: BriefingTopic[]): void {
    if (this.state.phase !== 'briefing') {
      return; // a late block for an alarm nobody is looking at: ignore it
    }
    this.cancelWait();
    if (this.state.topics.length > 0) {
      this.tts.stop(); // the offline greeting was already said: do not say it twice
    }
    this.set({ ...this.state, topics });
    topics.forEach(topic => this.tts.speak(topic.text));
  }

  /** The person closes the morning block. */
  close(): void {
    this.cancelWait();
    this.tts.stop();
    this.native.release().catch(() => undefined);
    this.set(IDLE);
  }

  private cancelWait(): void {
    if (this.waiting !== null) {
      this.timers.clear(this.waiting);
      this.waiting = null;
    }
  }
}
