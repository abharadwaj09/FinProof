import type { ComponentProps } from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-sm px-4 h-11 text-sm font-medium cursor-pointer disabled:text-muted-foreground disabled:border-dashed disabled:cursor-not-allowed transition-colors",
  {
    variants: {
      variant: {
        default: "bg-primary text-[var(--on-action)] hover:underline",
        outline:
          "border border-border bg-background enabled:hover:underline aria-pressed:bg-primary aria-pressed:text-[var(--on-action)]",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

export function Button({
  className,
  variant,
  asChild = false,
  ...props
}: ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return (
    <Comp
      data-slot="button"
      className={cn(buttonVariants({ variant, className }))}
      {...props}
    />
  );
}
