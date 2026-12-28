import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors duration-state-change",
  {
    variants: {
      variant: {
        default:
          "border-outline bg-surface-container-high text-on-surface",
        secondary:
          "border-outline-variant bg-surface-container text-on-surface-variant",
        outline:
          "border-outline-variant bg-transparent text-on-surface-variant",
        success:
          "border-outline-variant bg-success-container text-on-success-container",
        warning:
          "border-warning/35 bg-warning/10 text-warning",
        destructive:
          "border-error/35 bg-error/10 text-error",
      },
    },
    defaultVariants: {
      variant: "secondary",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <span className={cn(badgeVariants({ variant }), className)} {...props} />
  );
}
