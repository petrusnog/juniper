import { NativeModules, PermissionsAndroid, Platform } from 'react-native';

/** What the phone knows about an alarm that is ringing right now. */
export interface ActiveAlarm {
  alarmId: string;
  /** The music chosen by the brain, when the pack had one. */
  trackUrl?: string;
  trackTitle?: string;
}

export interface DeviceLocation {
  city?: string;
  latitude: number;
  longitude: number;
}

/** The only thing the app knows about the Android alarm: the Kotlin module `JuniperAlarm`. */
export interface NativeAlarm {
  /** The whole schedule (JSON of `alarm.schedule`): the phone reschedules its next alarm. */
  setSchedule(json: string): Promise<void>;
  /** A pack (JSON of `alarm.pack`) for the next time that alarm rings. */
  storePack(json: string): Promise<void>;
  /** The alarm that is ringing now, or null. */
  active(): Promise<ActiveAlarm | null>;
  /** Stops the fallback ringtone only (the music took over); the phrases go on. */
  silence(): Promise<void>;
  /** Stops everything: sound, phrases and the notification. */
  dismiss(): Promise<void>;
  /** Brings the alarm screen back in front of the music app. */
  bringToFront(): Promise<void>;
  /** The morning block was closed: stop showing over the lock screen and ask to unlock. */
  release(): Promise<void>;
  /** The coarse position, or null (no permission, no fix). */
  location(): Promise<DeviceLocation | null>;
  /** Asks the person for the coarse location, once per process. */
  requestLocationPermission(): Promise<boolean>;
}

interface Bridge {
  setSchedule(json: string): Promise<void>;
  storePack(json: string): Promise<void>;
  active(): Promise<string | null>;
  silence(): Promise<void>;
  dismiss(): Promise<void>;
  bringToFront(): Promise<void>;
  release(): Promise<void>;
  location(): Promise<string | null>;
}

const bridge = (): Bridge | undefined =>
  NativeModules.JuniperAlarm as Bridge | undefined;

let asked = false;

export function parseJson<T>(text: string | null | undefined): T | null {
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    return null;
  }
}

export const nativeAlarm: NativeAlarm = {
  async setSchedule(json) {
    await bridge()?.setSchedule(json);
  },
  async storePack(json) {
    await bridge()?.storePack(json);
  },
  async active() {
    try {
      return parseJson<ActiveAlarm>(await bridge()?.active());
    } catch {
      return null;
    }
  },
  async silence() {
    await bridge()?.silence();
  },
  async dismiss() {
    await bridge()?.dismiss();
  },
  async bringToFront() {
    await bridge()?.bringToFront();
  },
  async release() {
    await bridge()?.release();
  },
  async location() {
    try {
      return parseJson<DeviceLocation>(await bridge()?.location());
    } catch {
      return null;
    }
  },
  async requestLocationPermission() {
    if (Platform.OS !== 'android') {
      return false;
    }
    const permission = PermissionsAndroid.PERMISSIONS.ACCESS_COARSE_LOCATION;
    if (await PermissionsAndroid.check(permission)) {
      return true;
    }
    if (asked) {
      return false;
    }
    asked = true;
    return (
      (await PermissionsAndroid.request(permission)) ===
      PermissionsAndroid.RESULTS.GRANTED
    );
  },
};
