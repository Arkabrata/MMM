import { describe, expect, it } from "vitest";
import { channelColor, compact, money, pct, ratio, runLabel, signed, signedPct } from "./format";
import { allocationCsv } from "./pages/Optimiser";

describe("format", () => {
  it("formats amounts", () => {
    expect(money(84296.7)).toBe("84,297");
    expect(money(null)).toBe("–");
    expect(compact(1200)).toBe("1.2k");
    expect(compact(3_400_000)).toBe("3.4M");
    expect(compact(950)).toBe("950");
  });

  it("formats ratios and percentages", () => {
    expect(ratio(4.9129)).toBe("4.91");
    expect(ratio(Number.NaN)).toBe("–");
    expect(pct(0.436)).toBe("44%");
    expect(signedPct(0.0412)).toBe("+4.1%");
    expect(signedPct(-0.3, 0)).toBe("-30%");
    expect(signed(16897)).toBe("+16,897");
    expect(signed(-8690)).toBe("−8,690");
  });

  it("turns run ids into dates", () => {
    expect(runLabel("run_20261217_174959")).toMatch(/17 Dec 2026/);
    expect(runLabel("something_else")).toBe("something_else");
  });

  it("gives each channel a stable colour", () => {
    const channels = ["meta", "youtube"];
    expect(channelColor("meta", channels)).not.toBe(channelColor("youtube", channels));
    expect(channelColor("meta", channels)).toBe(channelColor("meta", channels));
  });
});

describe("allocationCsv", () => {
  it("exports a header and one row per channel", () => {
    const csv = allocationCsv([
      {
        channel: "x1", current_spend: 100, optimal_spend: 120, spend_change: 20, spend_change_pct: 0.2,
        current_outcome: 500, optimal_outcome: 560, current_roi: 5, optimal_roi: 4.67, optimal_marginal_roi: 3,
        min_allowed_spend: 70, max_allowed_spend: 130,
      },
    ]);
    const [header, row] = csv.split("\n");
    expect(header).toBe("channel,current_spend,optimal_spend,spend_change,spend_change_pct,current_roi,optimal_roi,optimal_marginal_roi");
    expect(row).toBe("x1,100,120,20,0.2,5,4.67,3");
  });
});
