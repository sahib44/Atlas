import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Approvals } from "./Approvals";
import { Notifications } from "./Inbox";

function workspace(component: React.ReactNode, path = "/approvals") {
  window.history.replaceState(null, "", path);
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(<QueryClientProvider client={cache}><BrowserRouter>{component}</BrowserRouter></QueryClientProvider>);
  return { ...view, cache };
}

afterEach(() => vi.unstubAllGlobals());

describe("Approval previews", () => {
  it("keeps the preview in the workspace, links to the original record and clears a filtered-out selection", async () => {
    const nomination = {
      id: "nomination", kind: "judge", title: "Short Film judge nomination", status: "pending",
      context: "Example Judge · Short Film", department: "Group Projects", submitter: "Example Head",
      summary: "Documentary editor", reference: "request", href: "/recruitment?event_year=2027&candidate=nomination",
    };
    const campaign = {
      id: "campaign", kind: "campaign", title: "Invitation campaign", status: "pending",
      reference: "campaign", href: "/campaigns/campaign",
    };
    vi.stubGlobal("fetch", vi.fn(async path => {
      const kind = new URL(path, window.location.origin).searchParams.get("kind");
      const items = kind === "judge" ? [nomination] : kind === "ticket" ? [] : [nomination, campaign];
      return Response.json({ items, total: items.length, total_all: 2, pending_count: 2, page: 1, page_size: 25 });
    }));
    const user = userEvent.setup();
    workspace(<Approvals reviewer />);
    const preview = within(screen.getByRole("region", { name: "Selected approval record" }));
    expect(await preview.findByRole("heading", { name: nomination.title })).toBeVisible();
    expect(preview.getByRole("link", { name: "Open nomination" })).toHaveAttribute("href", nomination.href);
    await user.click(screen.getByRole("button", { name: /Invitation campaign/ }));
    expect(preview.getByRole("link", { name: "Open campaign" })).toHaveAttribute("href", campaign.href);
    expect(preview.queryByRole("button")).toBeNull();
    expect(location.pathname).toBe("/approvals");
    await user.click(screen.getByRole("button", { name: "Tickets" }));
    expect(await screen.findByText("No pending approvals in this view.")).toBeVisible();
    expect(screen.getByRole("button", { name: "All · 2" })).toBeVisible();
  });

  it("falls back to an available record when a previous selection has resolved", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({
      items: [{ id: "current", kind: "ticket", title: "Deadline reply", reference: "TKT-001",
        status: "pending", href: "/tickets/one?draft=current" }],
      total: 1, total_all: 1, pending_count: 1, page: 1, page_size: 25,
    })));
    workspace(<Approvals reviewer />, "/approvals?record=resolved");
    const preview = within(screen.getByRole("region", { name: "Selected approval record" }));
    expect(await preview.findByRole("heading", { name: "Deadline reply" })).toBeVisible();
    expect(screen.getByRole("button", { name: /Deadline reply/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("keeps a matching selection through filter changes, including on a later result page", async () => {
    const nomination = {
      id: "5da73d00-8323-417e-8dc1-afa85beab417", kind: "judge", title: "Short Film judge nomination",
      status: "pending", reference: "request", href: "/recruitment?event_year=2027&candidate=nomination",
    };
    const firstJudge = { ...nomination, id: "first", title: "Photography judge nomination" };
    const campaign = {
      id: "campaign", kind: "campaign", title: "Invitation campaign", status: "pending",
      reference: "campaign", href: "/campaigns/campaign",
    };
    vi.stubGlobal("fetch", vi.fn(async path => {
      const params = new URL(path, window.location.origin).searchParams;
      const anchored = params.get("anchor") === nomination.id;
      const kind = params.get("kind");
      const items = kind === "judge" ? [firstJudge, nomination] : kind === "campaign" ? [campaign]
        : anchored ? [nomination] : [campaign, firstJudge];
      return Response.json({ items, total: kind ? items.length : 3, total_all: 3,
        pending_count: 3, page: anchored && !kind ? 2 : 1, page_size: 2 });
    }));
    const user = userEvent.setup();
    workspace(<Approvals reviewer />, "/approvals?kind=judge");
    const preview = within(screen.getByRole("region", { name: "Selected approval record" }));
    await user.click(await screen.findByRole("button", { name: /Short Film judge nomination/ }));
    await user.click(screen.getByRole("button", { name: "All · 3" }));
    expect(await preview.findByRole("heading", { name: nomination.title })).toBeVisible();
    expect(screen.getByText("3 records · Page 2 of 2")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Judges" }));
    expect(await preview.findByRole("heading", { name: nomination.title })).toBeVisible();
    expect(screen.getByRole("button", { name: /Short Film judge nomination/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Campaigns" }));
    expect(await preview.findByRole("heading", { name: campaign.title })).toBeVisible();
  });
});

describe("Notification popover", () => {
  it("focuses the drawer, restores focus on Escape and dismisses on outside click", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ unread_count: 0, items: [] })));
    const user = userEvent.setup();
    workspace(<><Notifications /><button>Outside</button></>);
    const bell = screen.getByRole("button", { name: "Notifications (0 unread)" });
    bell.focus();
    await user.keyboard("{Enter}");
    const drawer = screen.getByRole("dialog", { name: "Notifications" });
    expect(within(drawer).getByRole("heading")).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(bell).toHaveFocus();
    expect(drawer).not.toBeInTheDocument();
    await user.click(bell);
    await user.click(screen.getByRole("button", { name: "Outside" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
