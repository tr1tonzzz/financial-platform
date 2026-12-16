import { useRef, useState, type ReactNode } from "react";
import { LogOut, ArrowUpRight, ChevronDown, Menu } from "lucide-react";
import { BrandMark } from "../components/BrandMark";
import { ModuleLink } from "../components/ModuleLink";
import { workspaceRoutes, workspaceUrl } from "../workspaceRoutes";
import type { WorkspacePage } from "../types";

export function ApplicationShell({
  page,
  company,
  user,
  onLogout,
  children,
}: {
  page: WorkspacePage;
  company: string;
  user: { username: string; role: "operator" | "investor" };
  onLogout: () => void;
  children: ReactNode;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const currentModule = workspaceRoutes.find((item) => item.page === page)!;
  return (
    <div className="application">
      <a className="skip-link" href="#workspace-main">
        Đến nội dung chính
      </a>
      {/* Một thanh trên cùng gồm thương hiệu, module và tài khoản, cố định khi cuộn
          để người dùng luôn chuyển module được mà không mất nhiều chiều cao màn hình. */}
      <header className="application-header">
        <ModuleLink
          className="application-brand"
          href="/"
          aria-label="Trang doanh nghiệp Financial Data Platform"
        >
          <span className="application-mark">
            <BrandMark />
          </span>
          <span>
            <strong>Financial Data Platform</strong>
            <small>Dữ liệu & phân tích doanh nghiệp</small>
          </span>
        </ModuleLink>
        <nav
          className="module-navigation"
          aria-label="Các module của hệ thống"
          onKeyDown={(event) => {
            if (event.key === "Escape" && menuOpen) {
              setMenuOpen(false);
              menuButton.current?.focus();
            }
          }}
        >
          <button
            ref={menuButton}
            className="module-menu-toggle"
            aria-expanded={menuOpen}
            aria-controls="module-links"
            onClick={() => setMenuOpen((open) => !open)}
          >
            <Menu size={18} aria-hidden="true" />
            <strong>{currentModule.label}</strong>
            <ChevronDown size={16} aria-hidden="true" />
          </button>
          <div id="module-links" className={menuOpen ? "module-menu-open" : ""}>
            {workspaceRoutes
              .filter(
                (item) => item.page !== "manage" || user.role === "operator",
              )
              .map((item) => (
                <ModuleLink
                  key={item.page}
                  onClick={() => setMenuOpen(false)}
                  href={workspaceUrl(item.page, {
                    company:
                      item.page === "comparison"
                        ? undefined
                        : company || undefined,
                    companies:
                      item.page === "comparison" && company
                        ? [company]
                        : undefined,
                  })}
                  aria-current={page === item.page ? "page" : undefined}
                >
                  {item.label}
                  {item.page === "manage" && (
                    <ArrowUpRight size={14} aria-hidden="true" />
                  )}
                </ModuleLink>
              ))}
          </div>
        </nav>
        <div className="application-account">
          <span className="account-initial" aria-hidden="true">
            {user.username.slice(0, 1).toUpperCase()}
          </span>
          <span>
            <strong>{user.username}</strong>
            <small>
              {user.role === "operator" ? "Người vận hành" : "Nhà đầu tư"}
            </small>
          </span>
          <button
            className="account-logout"
            onClick={onLogout}
            aria-label="Đăng xuất"
            title="Đăng xuất"
          >
            <LogOut size={18} aria-hidden="true" />
          </button>
        </div>
      </header>
      <main
        id="workspace-main"
        className={`module-main module-${page}`}
        tabIndex={-1}
      >
        {children}
      </main>
      <footer className="application-footer">
        <span>Financial Data Platform</span>
        <span>
          Số liệu đi cùng chứng từ nguồn. Trạng thái duyệt được giữ theo từng
          bản.
        </span>
      </footer>
    </div>
  );
}
