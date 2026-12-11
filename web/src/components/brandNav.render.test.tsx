// @vitest-environment jsdom
import type { ComponentType, RefObject } from "react";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { pt } from "@/i18n/pt";
import { BrandNavBrand, SidebarNavLink } from "@/App";
import { partitionBrandNav } from "./brandNav";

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

const LAB = [
  item("/chat", "Chat", "chat"),
  item("/profiles", "Profiles", "profiles"),
  item("/kanban", "Kanban"),
  item("/suites", "Suites"),
  item("/cron", "Cron", "cron"),
  item("/ondas", "Ondas"),
  item("/na-mesa", "Na mesa"),
  item("/modo-foco", "Foco"),
  item("/models", "Models", "models"),
  item("/config", "Config"),
  item("/system", "System"),
];

function renderBrand(perfil: "admin" | "dev", gearOpen: boolean): string {
  const nav = partitionBrandNav(LAB, perfil);
  return render(
    <BrandNavBrand
      agenda={nav.agenda}
      closeMobile={() => {}}
      collapsed={false}
      gear={nav.gear}
      gearOpen={gearOpen}
      onToggleGear={() => {}}
      top={nav.top}
      t={pt}
      tooltipWarmRef={tooltipWarmRef}
    />,
  );
}

describe("SidebarNavLink brand labels", () => {
  it("renders the brand PT-BR labels in top order", () => {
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

describe("BrandNavBrand profile groups", () => {
  it("renders the admin top, agenda and a closed gear", () => {
    const html = renderBrand("admin", false);

    inOrder(html, ["Bots", "Tarefas", "Ondas", "Agenda", "Configurações"]);
    expect(html).toMatch(/aria-expanded="false"/);
    expect(html).toMatch(/data-brand-nav-group="gear"/);
  });

  it("renders the dev top without any config group", () => {
    const html = renderBrand("dev", false);

    inOrder(html, ["Conversa", "Bots", "Suítes", "Tarefas", "Na mesa", "Ondas", "Agenda", "Foco"]);
    expect(html).not.toMatch(/>Configurações</);
    expect(html).not.toMatch(/>Sistema</);
    expect(html).not.toMatch(/>Restart Gateway</);
    expect(html).not.toMatch(/>Config</);
    expect(html).not.toMatch(/>Modelos</);
  });

  it("shows the gear label when the sidebar is expanded", () => {
    const html = renderBrand("admin", true);
    expect(html).toMatch(/data-brand-nav-group="gear"/);
    expect(html).toMatch(/aria-expanded="true"/);
  });
});
