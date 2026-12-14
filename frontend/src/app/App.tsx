import { ThemeProvider } from "@/theme/ThemeProvider";
import { AppShell } from "./AppShell";

export interface AppProps {
  autoInitialize?: boolean;
}

/** Root application component configuring global dark/light theme and research workspace. */
export function App({ autoInitialize = true }: AppProps) {
  return (
    <ThemeProvider>
      <AppShell autoInitialize={autoInitialize} />
    </ThemeProvider>
  );
}
