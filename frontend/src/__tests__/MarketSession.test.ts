import { describe, expect, it } from "vitest";
import { classifyCmeSession } from "../lib/marketSession";

describe("classifyCmeSession", () => {
  it("detects RTH opening range on a regular weekday morning (Wed 09:35 ET)", () => {
    const info = classifyCmeSession(new Date("2026-11-18T09:35:00-05:00"));
    expect(info.isMarketOpen).toBe(true);
    expect(info.isRth).toBe(true);
    expect(info.phase).toBe("RTH_OPENING_RANGE");
    expect(info.badgeLabel).toContain("Opening Range");
    expect(info.referenceNote).toContain("15m Opening Range");
  });

  it("detects overnight Globex after-hours ETH (Tue 22:15 ET)", () => {
    const info = classifyCmeSession(new Date("2026-11-17T22:15:00-05:00"));
    expect(info.isMarketOpen).toBe(true);
    expect(info.isRth).toBe(false);
    expect(info.phase).toBe("OVERNIGHT_GLOBEX");
    expect(info.badgeLabel).toContain("Overnight Globex");
    expect(info.referenceNote).toContain("09:30 ET RTH Open");
  });

  it("detects daily CME maintenance halt (Wed 17:30 ET)", () => {
    const info = classifyCmeSession(new Date("2026-11-18T17:30:00-05:00"));
    expect(info.isMarketOpen).toBe(false);
    expect(info.isRth).toBe(false);
    expect(info.phase).toBe("DAILY_MAINTENANCE");
    expect(info.countdownLabel).toContain("18:00 ET");
  });

  it("detects weekend closure (Sat 14:00 ET)", () => {
    const info = classifyCmeSession(new Date("2026-11-21T14:00:00-05:00"));
    expect(info.isMarketOpen).toBe(false);
    expect(info.isRth).toBe(false);
    expect(info.phase).toBe("WEEKEND_CLOSED");
    expect(info.badgeLabel).toContain("Weekend Closed");
  });

  it("detects Christmas Eve post-early-close and Christmas Day full closure", () => {
    const xmasEveNight = classifyCmeSession(new Date("2026-12-24T22:21:00-05:00"));
    expect(xmasEveNight.isMarketOpen).toBe(false);
    expect(xmasEveNight.isHoliday).toBe(true);
    expect(xmasEveNight.phase).toBe("HOLIDAY_EARLY_CLOSE");
    expect(xmasEveNight.holidayName).toBe("Christmas Eve");

    const xmasDay = classifyCmeSession(new Date("2026-12-25T10:30:00-05:00"));
    expect(xmasDay.isMarketOpen).toBe(false);
    expect(xmasDay.isHoliday).toBe(true);
    expect(xmasDay.phase).toBe("HOLIDAY_CLOSED");
    expect(xmasDay.holidayName).toBe("Christmas Day");
    expect(xmasDay.countdownLabel).toContain("Christmas Day");
  });
});
