// @vitest-environment jsdom
import type { ComponentType, RefObject } from "react";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { pt } from "@/i18n/pt";
import { BrandNavBrand, SidebarNavLink } from "@/App";

const Icon: ComponentType<{ className?: string }> = () => null;

interface Item {
  path: string;
  label: string;
  labelKey?: string;
  icon: ComponentType<{ className?: string }>;
}

const item = (path: string, label: string, labelKey?: string): Item => ({
  path,
  label,
  labelKey,
  icon: Icon,
});

const tooltipWarmRef = { current: 0 } as RefObject<number>;

function render(node: ReactNode): string {
  return renderToStaticMarkup(
    <MemoryRouter initialEntries={["/chat"]}>{node}</MemoryRouter>,
  );
}

function inOrder(html: string, labels: string[]): void {
  const indexes = labels.map((label) => html.indexOf(`>${label}<`));
  expect(indexes.every((index) => index >= 0)).toBe(true);
  expect(indexes).toEqual([...indexes].sort((a, b) => a - b));
}

describe("SidebarNavLink brand labels", () => {
  it("renders the brand PT-BR labels in primary order", () => {
    const items = [
      item("/chat", "Chat", "chat"),
      item("/profiles", "Profiles", "profiles"),
      item("/kanban", "Kanban"),
      item("/cron", "Cron", "cron"),
    ];

    const html = render(
      <ul>
        {items.map((entry) => (
          <SidebarNavLink
            brand
            closeMobile={() => {}}
            collapsed={false}
            item={entry}
            key={entry.path}
            t={pt}
            tooltipWarmRef={tooltipWarmRef}
          />
        ))}
      </ul>,
    );

    inOrder(html, ["Conversa", "Bots", "Tarefas", "Agenda"]);
    expect(html).not.toMatch(/>Chat</);
    expect(html).not.toMatch(/>Cron</);
  });

  it("keeps resolving labels from the locale for a plain theme", () => {
    const html = render(
      <ul>
        <SidebarNavLink
          closeMobile={() => {}}
          collapsed={false}
          item={item("/chat", "Chat", "chat")}
          t={pt}
          tooltipWarmRef={tooltipWarmRef}
        />
        <SidebarNavLink
          closeMobile={() => {}}
          collapsed={false}
          item={item("/cron", "Cron", "cron")}
          t={pt}
          tooltipWarmRef={tooltipWarmRef}
        />
      </ul>,
    );

    inOrder(html, ["Chat", "Cron"]);
    expect(html).not.toMatch(/>Conversa</);
    expect(html).not.toMatch(/>Agenda</);
  });
});

describe("BrandNavBrand advanced toggle", () => {
  const primary = [item("/chat", "Chat", "chat")];
  const advanced = [item("/models", "Models", "models")];

  const renderGroup = (collapsed: boolean) =>
    render(
      <BrandNavBrand
        advanced={advanced}
        advancedOpen
        closeMobile={() => {}}
        collapsed={collapsed}
        onToggleAdvanced={() => {}}
        primary={primary}
        t={pt}
        tooltipWarmRef={tooltipWarmRef}
      />,
    );

  it("hides the Avançado label when the sidebar is collapsed", () => {
    const html = renderGroup(true);
    expect(html).toMatch(
      /<span class="[^"]*lg:opacity-0[^"]*">Avançado<\/span>/,
    );
  });

  it("shows the Avançado label when the sidebar is expanded", () => {
    const html = renderGroup(false);
    expect(html).toMatch(
      /<span class="[^"]*lg:opacity-100[^"]*">Avançado<\/span>/,
    );
  });
});
