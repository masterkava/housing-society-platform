/** The look that the web apps and the phone app share. A test keeps `ui-web/styles.css` the same. */
export const colours = {
  ground: "#f3f0ec",
  panel: "#fff",
  ink: "#1d1a18",
  quiet: "#635b55",
  line: "#ddd6cf",
  brick: "#a8321a",
  "brick-dark": "#86260f",
  good: "#17633f",
  "good-soft": "#dff1e6",
  warn: "#7a4b00",
  "warn-soft": "#fdeecb",
  bad: "#9c1c1c",
  "bad-soft": "#fbe3e1",
  blue: "#1d4f8a",
  "blue-soft": "#e1ecf8",
} as const;

/** For pictures of buildings only. */
export const facade = {
  wall: "#8c2712",
  shade: "#5e1a0c",
  lit: "#ffd08a",
  dark: "#6b2010",
  sky: "#f0b48c",
  sun: "#fbe3c0",
} as const;

export const typeface = "Schibsted Grotesk";
/** Corner radius of controls and panels. */
export const radius = { control: 8, panel: 10 } as const;
/** The smallest height of something to touch. */
export const touch = 48;
