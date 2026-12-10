import { Stack } from "expo-router";
import { PlaybackProvider } from "../offline/player";
export default function Layout() {
  return (
    <PlaybackProvider>
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: "#11101a" },
          headerTintColor: "#ff71bf",
          contentStyle: { backgroundColor: "#11101a" },
        }}
      />
    </PlaybackProvider>
  );
}
