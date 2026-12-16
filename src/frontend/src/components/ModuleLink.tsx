import type { AnchorHTMLAttributes } from "react";
import { navigateWorkspace } from "../workspaceRoutes";

/** Giữ nguyên hành vi link của trình duyệt: mở tab mới, sao chép URL và quay lại. */
export function ModuleLink({
  href = "/",
  children,
  onClick,
  ...props
}: AnchorHTMLAttributes<HTMLAnchorElement>) {
  return (
    <a
      {...props}
      href={href}
      onClick={(event) => {
        onClick?.(event);
        if (
          event.defaultPrevented ||
          event.button !== 0 ||
          event.metaKey ||
          event.ctrlKey ||
          event.shiftKey ||
          event.altKey ||
          props.target === "_blank"
        )
          return;
        if (
          new URL(href, window.location.href).origin !== window.location.origin
        )
          return;
        event.preventDefault();
        navigateWorkspace(href);
        requestAnimationFrame(() => {
          document
            .getElementById("workspace-main")
            ?.focus({ preventScroll: true });
          window.scrollTo({ top: 0, behavior: "instant" });
        });
      }}
    >
      {children}
    </a>
  );
}
