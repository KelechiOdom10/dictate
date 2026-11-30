import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import path from "node:path";

test("annotation discard invokes only its granted cancel command, never stop packaging", async ({
  page,
}) => {
  const capability = JSON.parse(
    await readFile("src-tauri/capabilities/annotate-bar.json", "utf8"),
  );
  expect(capability.windows).toEqual(["annotate-bar"]);
  expect(capability.permissions).toContain("allow-annotate-cancel");
  const declared = await readFile("src-tauri/build.rs", "utf8");
  expect(declared).toContain('"annotate_cancel"');
  const granted: string[] = capability.permissions
    .filter((permission: string) => permission.startsWith("allow-"))
    .map((permission: string) => permission.slice(6).replaceAll("-", "_"));
  const commands: string[] = [];
  await page.exposeFunction("recordAnnotationCommand", (command: string) =>
    commands.push(command),
  );
  await page.route("http://dictate.test/**", async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    const file = path.join(
      process.cwd(),
      "dist",
      pathname === "/" ? "index.html" : pathname,
    );
    const contentType = file.endsWith(".js")
      ? "application/javascript"
      : file.endsWith(".css")
        ? "text/css"
        : file.endsWith(".woff2")
          ? "font/woff2"
          : "text/html";
    await route.fulfill({ body: await readFile(file), contentType });
  });
  await page.addInitScript(
    ({ granted }) => {
      let nextId = 0;
      Object.defineProperty(window, "__TAURI_EVENT_PLUGIN_INTERNALS__", {
        value: { unregisterListener() {} },
      });
      Object.defineProperty(window, "__TAURI_INTERNALS__", {
        value: {
          metadata: {
            currentWindow: { label: "annotate-bar" },
            currentWebview: { label: "annotate-bar" },
          },
          transformCallback: () => ++nextId,
          invoke: async (command: string) => {
            await Reflect.get(window, "recordAnnotationCommand")(command);
            if (command.startsWith("plugin:event|")) return ++nextId;
            if (!granted.includes(command))
              throw new Error(`Denied ${command}`);
            if (command === "annotate_bar_state")
              return {
                recording: true,
                startedAtMs: Date.now() - 42000,
                pen: false,
                starting: false,
                copied: false,
                hasImage: false,
              };
            if (command === "get_settings")
              return {
                version: 1,
                shortcut: "Alt+Shift+Space",
                shortcutMode: "hold",
                microphone: null,
                launchAtLogin: false,
                themeLight: "ember",
                themeDark: "ember",
                overlayPosition: "bottom",
                appearanceMode: "system",
                historyRetention: "week",
                speechModel: "base.en",
                pasteMethod: "paste",
                restoreClipboard: true,
                trailingSpace: false,
                capitalizeFirst: false,
                micMode: "onDemand",
                soundFeedback: false,
                debugRecordings: false,
                annotateShortcut: "Alt+Shift+KeyA",
                annotateEnabled: true,
                annotateShowInRecordings: false,
              };
          },
        },
      });
    },
    { granted },
  );
  await page.goto("http://dictate.test/?window=annotate-bar");
  const discard = page.getByRole("button", { name: "Discard annotation" });
  await expect(discard).toBeVisible();
  await discard.click();
  await expect
    .poll(
      () => commands.filter((command) => command === "annotate_cancel").length,
    )
    .toBe(1);
  await discard.press("Enter");
  await expect
    .poll(
      () => commands.filter((command) => command === "annotate_cancel").length,
    )
    .toBe(2);
  await discard.press("Space");
  await expect
    .poll(
      () => commands.filter((command) => command === "annotate_cancel").length,
    )
    .toBe(3);
  await discard.press("Escape");
  expect(
    commands.filter(
      (command) =>
        command.startsWith("annotate_") && command !== "annotate_bar_state",
    ),
  ).toEqual(["annotate_cancel", "annotate_cancel", "annotate_cancel"]);
});
