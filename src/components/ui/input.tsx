import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, type, ...props }, ref) => (
  <input
    ref={ref}
    type={type}
    className={cn(
      "flex h-9 w-full rounded border border-outline-variant bg-surface-container px-3 py-2 text-body-md text-on-surface transition-colors duration-state-change placeholder:text-on-surface-variant focus-visible:border-accent focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-45",
      className
    )}
    {...props}
  />
));
Input.displayName = "Input";
