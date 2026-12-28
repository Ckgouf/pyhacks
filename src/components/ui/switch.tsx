import * as React from "react";
import { cn } from "@/lib/utils";

interface SwitchProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  disabled?: boolean;
  id?: string;
}

export const Switch: React.FC<SwitchProps> = ({
  checked,
  onCheckedChange,
  disabled,
  id,
}) => (
  <button
    id={id}
    type="button"
    role="switch"
    aria-checked={checked}
    disabled={disabled}
    onClick={() => onCheckedChange(!checked)}
    className={cn(
      "relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45",
      checked
        ? "border-accent bg-accent"
        : "border-outline-variant bg-surface-container-high"
    )}
  >
    <span
      className={cn(
        "pointer-events-none inline-block h-3.5 w-3.5 rounded-full transition-transform duration-state-change",
        checked
          ? "translate-x-4 rtl:-translate-x-4 bg-primary"
          : "translate-x-0.5 rtl:-translate-x-0.5 bg-on-surface-variant"
      )}
    />
  </button>
);
