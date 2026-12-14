import type { Preview } from "@storybook/react";
import { useEffect } from "react";
import "@/styles/globals.css";
import { ThemeProvider, type ThemePreference, useTheme } from "@/theme/ThemeProvider";

function ThemeSync({ theme }: { theme: ThemePreference }) {
  const { setPreference } = useTheme();
  useEffect(() => {
    setPreference(theme);
  }, [setPreference, theme]);
  return null;
}

const preview: Preview = {
  globalTypes: {
    theme: {
      description: "ASL console theme",
      toolbar: {
        title: "Theme",
        icon: "mirror",
        items: [
          { value: "dark", title: "Dark" },
          { value: "light", title: "Light" },
        ],
        dynamicTitle: true,
      },
    },
  },
  initialGlobals: {
    theme: "dark",
  },
  decorators: [
    (Story, context) => {
      const theme = (context.globals.theme as ThemePreference) ?? "dark";
      return (
        <ThemeProvider defaultPreference={theme}>
          <ThemeSync theme={theme} />
          <div className="bg-app text-ink p-4 min-h-screen font-sans">
            <Story />
          </div>
        </ThemeProvider>
      );
    },
  ],
};

export default preview;
