import * as Menu from "@radix-ui/react-dropdown-menu";
import { cloneElement, isValidElement, type ComponentProps, type ReactElement, type ReactNode } from "react";

import { cn } from "@/lib/cn";

export const DropdownMenu = Menu.Root;
export const DropdownMenuTrigger = Menu.Trigger;

export function DropdownMenuContent({
  className,
  align = "end",
  ...props
}: ComponentProps<typeof Menu.Content>) {
  return (
    <Menu.Portal>
      <Menu.Content
        align={align}
        sideOffset={6}
        className={cn(
          "z-50 min-w-44 rounded-lg border border-border bg-surface p-1 shadow-lg data-[state=open]:animate-pop",
          className,
        )}
        {...props}
      />
    </Menu.Portal>
  );
}

export function DropdownMenuItem({
  className,
  icon,
  destructive,
  children,
  asChild,
  ...props
}: ComponentProps<typeof Menu.Item> & { icon?: ReactNode; destructive?: boolean }) {
  // Radix Slot needs exactly one child, so with asChild the icon moves inside it.
  const content =
    asChild && isValidElement<{ children?: ReactNode }>(children) ? (
      cloneElement(
        children as ReactElement<{ children?: ReactNode }>,
        undefined,
        icon,
        children.props.children,
      )
    ) : (
      <>
        {icon}
        {children}
      </>
    );
  return (
    <Menu.Item
      asChild={asChild}
      className={cn(
        "flex h-8 cursor-pointer items-center gap-2 rounded-md px-2 text-[13px] text-fg outline-none select-none data-[disabled]:opacity-50 data-[highlighted]:bg-surface-2 [&_svg]:size-4 [&_svg]:text-fg-subtle",
        destructive && "text-critical data-[highlighted]:bg-critical-bg [&_svg]:text-critical",
        className,
      )}
      {...props}
    >
      {content}
    </Menu.Item>
  );
}

export function DropdownMenuSeparator() {
  return <Menu.Separator className="-mx-1 my-1 h-px bg-border" />;
}

export function DropdownMenuLabel({ children }: { children: ReactNode }) {
  return <Menu.Label className="px-2 pt-1.5 pb-1 text-2xs font-medium text-fg-subtle">{children}</Menu.Label>;
}
