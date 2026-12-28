import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded text-label-lg font-medium transition-colors duration-state-change ease-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1 focus-visible:ring-offset-surface disabled:pointer-events-none disabled:opacity-40",
  {
    variants: {
      variant: {
        default: "bg-primary text-on-primary hover:opacity-90",
        secondary:
          "bg-secondary text-on-secondary border border-outline-variant hover:bg-surface-container-high hover:border-outline",
        outline:
          "border border-outline-variant bg-transparent text-on-surface-variant hover:text-on-surface hover:bg-surface-container-high hover:border-outline",
        ghost:
          "bg-transparent text-on-surface-variant hover:text-on-surface hover:bg-surface-container-high",
        destructive: "bg-error text-on-surface hover:bg-error/90",
      },
      size: {
        default: "h-9 px-4 py-2",
        sm: "h-8 rounded px-3 text-label-sm",
        lg: "h-9 rounded px-4 text-label-lg",
        icon: "h-8 w-8 rounded",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, ...props }, ref) => (
    <button
      ref={ref}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
);
Button.displayName = "Button";
