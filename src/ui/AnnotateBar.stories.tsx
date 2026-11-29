import { useState } from "react";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, userEvent, within } from "storybook/test";
import {
  AnnotateBar,
  AnnotateCopiedBar,
  AnnotateStartingBar,
} from "./AnnotateBar";

const meta = {
  title: "Components/AnnotateBar",
  component: AnnotateBar,
  args: { seconds: 42, pen: false, onPen: fn(), onStop: fn(), onCancel: fn() },
  decorators: [
    (Story) => (
      // The size of the floating bar's panel (`ink::BAR_WIDTH` × `BAR_HEIGHT`).
      <div className="story-annotate-bar" style={{ width: 204, height: 44 }}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof AnnotateBar>;
export default meta;
type Story = StoryObj<typeof meta>;

export const Recording: Story = {
  play: async ({ canvasElement, args }) => {
    const bar = within(canvasElement);
    await expect(bar.getByRole("timer")).toHaveTextContent("00:42");
    const pen = bar.getByRole("button", { name: "Draw with the mouse" });
    await expect(pen).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(pen);
    await expect(args.onPen).toHaveBeenCalledOnce();
    await userEvent.click(bar.getByRole("button", { name: "Stop recording" }));
    await expect(args.onStop).toHaveBeenCalledOnce();
    const toolbar = bar.getByRole("toolbar", { name: "Annotate" });
    await expect(toolbar.scrollWidth).toBeLessThanOrEqual(toolbar.clientWidth);
    const bounds = toolbar.getBoundingClientRect();
    const stop = bar
      .getByRole("button", { name: "Stop recording" })
      .getBoundingClientRect();
    const discard = bar
      .getByRole("button", { name: "Discard annotation" })
      .getBoundingClientRect();
    await expect(bounds.width).toBe(204);
    await expect(bounds.height).toBe(44);
    await expect(stop.width).toBe(28);
    await expect(bounds.right - discard.right).toBe(8);
    await expect(discard.left - stop.right).toBe(8);
    await expect(stop.left - pen.getBoundingClientRect().right).toBe(8);
    const dot = toolbar
      .querySelector(".ui-record-dot")!
      .getBoundingClientRect();
    const timer = bar.getByRole("timer").getBoundingClientRect();
    await expect(dot.left - bounds.left).toBe(16);
    await expect(timer.left - bounds.left).toBe(32);
    await expect(pen.getBoundingClientRect().left - bounds.left).toBe(96);
    await expect(stop.left - bounds.left).toBe(132);
  },
};

export const Discard: Story = {
  name: "Recording / discard by click or keyboard, not Escape",
  play: async ({ canvasElement, args }) => {
    const bar = within(canvasElement);
    const discard = bar.getByRole("button", { name: "Discard annotation" });
    await userEvent.click(discard);
    await expect(args.onCancel).toHaveBeenCalledTimes(1);
    discard.focus();
    await userEvent.keyboard("{Enter}");
    await expect(args.onCancel).toHaveBeenCalledTimes(2);
    await userEvent.keyboard(" ");
    await expect(args.onCancel).toHaveBeenCalledTimes(3);
    await userEvent.keyboard("{Escape}");
    await expect(args.onCancel).toHaveBeenCalledTimes(3);
    await expect(args.onPen).not.toHaveBeenCalled();
    await expect(args.onStop).not.toHaveBeenCalled();
  },
};

export const StableGeometry: Story = {
  name: "All states / fixed native panel geometry",
  render: (args) => (
    <section aria-label="Bar states">
      <section aria-label="Recording" style={barSize}>
        <AnnotateBar {...args} />
      </section>
      <section aria-label="Drawing" style={barSize}>
        <AnnotateBar {...args} pen />
      </section>
      <section aria-label="Starting" style={barSize}>
        <AnnotateStartingBar />
      </section>
      {[false, true].flatMap((hasImage) =>
        [false, true].map((imageCopied) => (
          <section
            key={`${hasImage}-${imageCopied}`}
            aria-label={`Copied ${hasImage} ${imageCopied}`}
            style={barSize}
          >
            <AnnotateCopiedBar
              hasImage={hasImage}
              imageCopied={imageCopied}
              onCopyImage={fn()}
              onClose={fn()}
            />
          </section>
        )),
      )}
    </section>
  ),
  play: async ({ canvasElement }) => {
    const bar = within(canvasElement);
    for (const toolbar of bar.getAllByRole("toolbar")) {
      await expect(toolbar.getBoundingClientRect().width).toBe(204);
      await expect(toolbar.getBoundingClientRect().height).toBe(44);
      await expect(toolbar.scrollWidth).toBeLessThanOrEqual(
        toolbar.clientWidth,
      );
      for (const button of within(toolbar).queryAllByRole("button")) {
        const bounds = button.getBoundingClientRect();
        await expect(bounds.width).toBe(28);
        await expect(bounds.left).toBeGreaterThanOrEqual(
          toolbar.getBoundingClientRect().left,
        );
        await expect(bounds.right).toBeLessThanOrEqual(
          toolbar.getBoundingClientRect().right,
        );
      }
    }
    for (const label of ["Recording", "Drawing"]) {
      const region = within(bar.getByRole("region", { name: label }));
      const toolbar = region.getByRole("toolbar").getBoundingClientRect();
      const stop = region
        .getByRole("button", { name: "Stop recording" })
        .getBoundingClientRect();
      const pen = region
        .getByRole("button", { name: /Draw with the mouse|Stop drawing/ })
        .getBoundingClientRect();
      const discard = region
        .getByRole("button", { name: "Discard annotation" })
        .getBoundingClientRect();
      await expect(toolbar.right - discard.right).toBe(8);
      await expect(discard.left - stop.right).toBe(8);
      await expect(stop.left - pen.right).toBe(8);
      await expect(pen.left - toolbar.left).toBe(96);
      await expect(stop.left - toolbar.left).toBe(132);
      await expect(pen.width).toBe(28);
    }
  },
};

export const PenMode: Story = {
  args: { seconds: 75, pen: true },
  play: async ({ canvasElement }) => {
    const bar = within(canvasElement);
    await expect(bar.getByRole("timer")).toHaveTextContent("01:15");
    await expect(
      bar.getByRole("button", { name: "Stop drawing (Esc)" }),
    ).toHaveAttribute("aria-pressed", "true");
  },
};

export const LongSession: Story = {
  args: { seconds: 9 * 60 + 59 },
  play: async ({ canvasElement }) => {
    const toolbar = within(canvasElement).getByRole("toolbar");
    await expect(toolbar).toHaveTextContent("09:59");
    await expect(toolbar.scrollWidth).toBeLessThanOrEqual(toolbar.clientWidth);
  },
};

export const TogglePen: Story = {
  name: "Pen / toggles on click",
  render: (args) => {
    const [pen, setPen] = useState(false);
    return <AnnotateBar {...args} pen={pen} onPen={() => setPen(!pen)} />;
  },
  play: async ({ canvasElement }) => {
    const bar = within(canvasElement);
    await userEvent.click(
      bar.getByRole("button", { name: "Draw with the mouse" }),
    );
    await expect(
      bar.getByRole("button", { name: "Stop drawing (Esc)" }),
    ).toHaveAttribute("aria-pressed", "true");
  },
};

const barSize = { width: 204, height: 44 };

function CopiedDemo() {
  const [imageCopied, setImageCopied] = useState(false);
  const [closed, setClosed] = useState(false);
  if (closed) return <p>Closed</p>;
  return (
    <div className="story-annotate-bar" style={barSize}>
      <AnnotateCopiedBar
        hasImage
        imageCopied={imageCopied}
        onCopyImage={() => setImageCopied(true)}
        onClose={() => setClosed(true)}
      />
    </div>
  );
}

export const Starting: Story = {
  name: "Starting / shown the moment the shortcut is pressed",
  render: () => <AnnotateStartingBar />,
  play: async ({ canvasElement }) => {
    const bar = within(canvasElement);
    await expect(bar.getByRole("status")).toHaveTextContent("Starting…");
    await expect(bar.queryByRole("button")).toBeNull();
    const toolbar = bar.getByRole("toolbar", { name: "Annotate" });
    await expect(toolbar.scrollWidth).toBeLessThanOrEqual(toolbar.clientWidth);
  },
};

export const Copied: Story = {
  name: "Copied / with image",
  render: () => <CopiedDemo />,
  play: async ({ canvasElement }) => {
    const bar = within(canvasElement);
    await expect(bar.getByRole("status")).toHaveTextContent("Copied");
    const toolbar = bar.getByRole("toolbar", { name: "Annotation" });
    await expect(toolbar.scrollWidth).toBeLessThanOrEqual(toolbar.clientWidth);
  },
};

export const CopyImageAndClose: Story = {
  name: "Copied / copy image, then close",
  render: () => <CopiedDemo />,
  play: async ({ canvasElement }) => {
    const bar = within(canvasElement);
    await userEvent.click(bar.getByRole("button", { name: "Copy image" }));
    await expect(bar.getByRole("status")).toHaveTextContent("Image copied");
    await userEvent.click(bar.getByRole("button", { name: "Close" }));
    await expect(bar.getByText("Closed")).toBeInTheDocument();
  },
};

export const CopiedWithoutImage: Story = {
  name: "Copied / no frames",
  render: () => (
    <div className="story-annotate-bar" style={barSize}>
      <AnnotateCopiedBar
        hasImage={false}
        imageCopied={false}
        onCopyImage={fn()}
        onClose={fn()}
      />
    </div>
  ),
  play: async ({ canvasElement }) => {
    const bar = within(canvasElement);
    await expect(bar.queryByRole("button", { name: "Copy image" })).toBeNull();
    await expect(bar.getByRole("button", { name: "Close" })).toBeVisible();
  },
};
