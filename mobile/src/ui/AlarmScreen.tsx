import React, { useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { AlarmState, BriefingTopic } from '../alarm/AlarmController';
import { clockText } from '../alarm/clock';
import { Text } from '../theme/Text';
import { spacing } from '../theme/tokens';
import { useTheme } from '../theme/useTheme';

interface Props {
  state: AlarmState;
  onDismiss: () => void;
  onClose: () => void;
  /** Injected by tests; the screen reads the clock once a second. */
  now?: () => Date;
}

/** The icon of the button: a power symbol drawn with views (no icon font in the app). */
function PowerIcon({ color }: { color: string }) {
  return (
    <View style={styles.iconBox} testID="alarm-icon">
      <View style={[styles.iconArc, { borderColor: color }]} />
      <View style={[styles.iconBar, { backgroundColor: color }]} />
    </View>
  );
}

function Topic({ topic }: { topic: BriefingTopic }) {
  const theme = useTheme();
  return (
    <View style={[styles.topic, { borderColor: theme.border }]}>
      <Text style={[styles.topicTitle, { color: theme.accent }]}>
        {topic.title}
      </Text>
      <Text style={{ color: topic.ok ? theme.ink : theme.muted }}>
        {topic.text}
      </Text>
    </View>
  );
}

/**
 * The alarm screen (ADR-040): the time in big digits and one round button, with an icon and no
 * words, to turn it off. After that the same screen shows the morning block being said.
 */
export function AlarmScreen({ state, onDismiss, onClose, now }: Props) {
  const theme = useTheme();
  const read = now ?? (() => new Date());
  const [time, setTime] = useState(clockText(read()));
  useEffect(() => {
    const timer = setInterval(() => setTime(clockText(read())), 1000);
    return () => clearInterval(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (state.phase === 'briefing') {
    return (
      <View
        style={[styles.fill, { backgroundColor: theme.background }]}
        testID="alarm-briefing"
      >
        <Text style={[styles.smallClock, { color: theme.accent }]}>{time}</Text>
        <ScrollView contentContainerStyle={styles.topics}>
          {state.topics.length === 0 ? (
            <Text style={{ color: theme.muted }}>...</Text>
          ) : (
            state.topics.map(topic => <Topic key={topic.id} topic={topic} />)
          )}
        </ScrollView>
        <Pressable
          testID="alarm-close"
          accessibilityRole="button"
          accessibilityLabel="Fechar"
          onPress={onClose}
          style={[styles.close, { borderColor: theme.border }]}
        >
          <Text style={{ color: theme.muted }}>x</Text>
        </Pressable>
      </View>
    );
  }
  return (
    <View
      style={[
        styles.fill,
        styles.center,
        { backgroundColor: theme.background },
      ]}
      testID="alarm-ringing"
    >
      <Text
        testID="alarm-clock"
        style={[styles.clock, { color: theme.accent }]}
        accessibilityRole="timer"
      >
        {time}
      </Text>
      <Pressable
        testID="alarm-dismiss"
        accessibilityRole="button"
        accessibilityLabel="Desligar alarme"
        onPress={onDismiss}
        style={[styles.button, { borderColor: theme.accent }]}
      >
        <PowerIcon color={theme.accent} />
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1, padding: spacing.xl },
  center: { alignItems: 'center', justifyContent: 'space-around' },
  clock: { fontSize: 96, fontWeight: '700', letterSpacing: 4 },
  smallClock: { fontSize: 40, fontWeight: '700', alignSelf: 'center' },
  button: {
    width: 128,
    height: 128,
    borderRadius: 64,
    borderWidth: 3,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconBox: { width: 56, height: 56, alignItems: 'center' },
  iconArc: {
    width: 48,
    height: 48,
    marginTop: 8,
    borderRadius: 24,
    borderWidth: 5,
    borderTopColor: 'transparent',
  },
  iconBar: {
    position: 'absolute',
    top: 0,
    width: 5,
    height: 28,
    borderRadius: 2,
  },
  topics: { gap: spacing.lg, paddingVertical: spacing.xl },
  topic: {
    borderWidth: StyleSheet.hairlineWidth,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  topicTitle: { fontWeight: '700', letterSpacing: 1 },
  close: {
    alignSelf: 'center',
    width: 48,
    height: 48,
    borderWidth: 1,
    borderRadius: 24,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
