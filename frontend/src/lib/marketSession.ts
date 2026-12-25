/**
 * Deterministic CME US Equity Index futures (MNQ/NQ/MES/ES) session & holiday classifier.
 * Operates purely in America/New_York time with zero external network dependencies.
 */

export type CmeSessionPhase =
  | "RTH_OPENING_RANGE"
  | "RTH_MORNING"
  | "RTH_MIDDAY"
  | "RTH_AFTERNOON"
  | "PRE_MARKET_ETH"
  | "POST_RTH_ETH"
  | "OVERNIGHT_GLOBEX"
  | "DAILY_MAINTENANCE"
  | "WEEKEND_CLOSED"
  | "HOLIDAY_CLOSED"
  | "HOLIDAY_EARLY_CLOSE";

export interface CmeSessionInfo {
  phase: CmeSessionPhase;
  isMarketOpen: boolean;
  isRth: boolean;
  isHoliday: boolean;
  holidayName: string | null;
  badgeLabel: string;
  shortLabel: string;
  tone: "emerald" | "sky" | "amber" | "rose";
  countdownLabel: string | null;
  referenceNote: string;
  etClockText: string;
  etHour: number;
  etMinute: number;
  etSecond: number;
  etWeekday: number; // 0=Sun .. 6=Sat
}

interface EtCalendarParts {
  year: number;
  month: number; // 1..12
  day: number; // 1..31
  weekday: number; // 0=Sun .. 6=Sat
  hour: number;
  minute: number;
  second: number;
  text: string;
}

const WEEKDAY_MAP: Record<string, number> = {
  Sun: 0,
  Mon: 1,
  Tue: 2,
  Wed: 3,
  Thu: 4,
  Fri: 5,
  Sat: 6,
};

const pad2 = (n: number): string => (n < 10 ? `0${n}` : `${n}`);

export function getEtCalendarParts(now: Date = new Date()): EtCalendarParts {
  try {
    const fmt = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      weekday: "short",
      hour12: false,
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    const map: Record<string, string> = {};
    for (const part of fmt.formatToParts(now)) {
      map[part.type] = part.value;
    }
    const year = Number(map.year ?? now.getUTCFullYear());
    const month = Number(map.month ?? now.getUTCMonth() + 1);
    const day = Number(map.day ?? now.getUTCDate());
    const weekday = WEEKDAY_MAP[map.weekday ?? ""] ?? now.getUTCDay();
    const hour = Number(map.hour ?? 0) % 24;
    const minute = Number(map.minute ?? 0);
    const second = Number(map.second ?? 0);
    return {
      year,
      month,
      day,
      weekday,
      hour,
      minute,
      second,
      text: `${pad2(hour)}:${pad2(minute)}:${pad2(second)} ET`,
    };
  } catch {
    const h = now.getHours();
    const m = now.getMinutes();
    const s = now.getSeconds();
    return {
      year: now.getFullYear(),
      month: now.getMonth() + 1,
      day: now.getDate(),
      weekday: now.getDay(),
      hour: h,
      minute: m,
      second: s,
      text: `${pad2(h)}:${pad2(m)}:${pad2(s)} ET`,
    };
  }
}

/** Anonymous Gregorian Easter algorithm returning [month, day] in UTC calendar. */
function computeEasterMonthDay(year: number): [number, number] {
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const d = Math.floor(b / 4);
  const e = b % 4;
  const f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4);
  const k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31);
  const day = ((h + l - 7 * m + 114) % 31) + 1;
  return [month, day];
}

function isGoodFriday(year: number, month: number, day: number): boolean {
  const [em, ed] = computeEasterMonthDay(year);
  const easter = new Date(Date.UTC(year, em - 1, ed));
  const gf = new Date(easter.getTime() - 2 * 24 * 60 * 60 * 1000);
  return gf.getUTCFullYear() === year && gf.getUTCMonth() + 1 === month && gf.getUTCDate() === day;
}

function nthWeekdayOfMonth(year: number, month: number, targetWeekday: number, n: number): number {
  const firstDow = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
  const offset = (targetWeekday - firstDow + 7) % 7;
  return 1 + offset + (n - 1) * 7;
}

function lastWeekdayOfMonth(year: number, month: number, targetWeekday: number): number {
  const lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const lastDow = new Date(Date.UTC(year, month - 1, lastDay)).getUTCDay();
  const offset = (lastDow - targetWeekday + 7) % 7;
  return lastDay - offset;
}

function observedFixedHoliday(year: number, month: number, day: number): [number, number] {
  const dow = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
  if (dow === 6) {
    const prev = new Date(Date.UTC(year, month - 1, day - 1));
    return [prev.getUTCMonth() + 1, prev.getUTCDate()];
  }
  if (dow === 0) {
    const next = new Date(Date.UTC(year, month - 1, day + 1));
    return [next.getUTCMonth() + 1, next.getUTCDate()];
  }
  return [month, day];
}

function getHolidaySchedule(
  year: number,
  month: number,
  day: number
): { name: string; fullClose: boolean; earlyCloseMin: number | null } | null {
  const [nyM, nyD] = observedFixedHoliday(year, 1, 1);
  if ((month === 1 && day === 1) || (month === nyM && day === nyD)) {
    return { name: "New Year's Day", fullClose: true, earlyCloseMin: null };
  }
  if (isGoodFriday(year, month, day)) {
    return { name: "Good Friday", fullClose: true, earlyCloseMin: null };
  }
  const [xmasM, xmasD] = observedFixedHoliday(year, 12, 25);
  if ((month === 12 && day === 25) || (month === xmasM && day === xmasD)) {
    return { name: "Christmas Day", fullClose: true, earlyCloseMin: null };
  }
  if (month === 12 && day === 24) {
    return { name: "Christmas Eve", fullClose: false, earlyCloseMin: 13 * 60 + 15 };
  }
  if (month === 1 && day === nthWeekdayOfMonth(year, 1, 1, 3)) {
    return { name: "MLK Jr. Day", fullClose: false, earlyCloseMin: 13 * 60 };
  }
  if (month === 2 && day === nthWeekdayOfMonth(year, 2, 1, 3)) {
    return { name: "Presidents' Day", fullClose: false, earlyCloseMin: 13 * 60 };
  }
  if (month === 5 && day === lastWeekdayOfMonth(year, 5, 1)) {
    return { name: "Memorial Day", fullClose: false, earlyCloseMin: 13 * 60 };
  }
  const [junM, junD] = observedFixedHoliday(year, 6, 19);
  if (month === junM && day === junD) {
    return { name: "Juneteenth", fullClose: false, earlyCloseMin: 13 * 60 };
  }
  const [julM, julD] = observedFixedHoliday(year, 7, 4);
  if (month === julM && day === julD) {
    return { name: "Independence Day", fullClose: false, earlyCloseMin: 13 * 60 };
  }
  if (month === 7 && day === 3) {
    return { name: "Independence Day Eve", fullClose: false, earlyCloseMin: 13 * 60 + 15 };
  }
  if (month === 9 && day === nthWeekdayOfMonth(year, 9, 1, 1)) {
    return { name: "Labor Day", fullClose: false, earlyCloseMin: 13 * 60 };
  }
  const thanksgivingDay = nthWeekdayOfMonth(year, 11, 4, 4);
  if (month === 11 && day === thanksgivingDay) {
    return { name: "Thanksgiving", fullClose: false, earlyCloseMin: 13 * 60 };
  }
  if (month === 11 && day === thanksgivingDay + 1) {
    return { name: "Black Friday", fullClose: false, earlyCloseMin: 13 * 60 + 15 };
  }
  return null;
}

export function classifyCmeSession(now: Date = new Date()): CmeSessionInfo {
  const et = getEtCalendarParts(now);
  const mins = et.hour * 60 + et.minute;
  const holiday = getHolidaySchedule(et.year, et.month, et.day);
  const isWeekend =
    et.weekday === 6 ||
    (et.weekday === 5 && mins >= 17 * 60) ||
    (et.weekday === 0 && mins < 18 * 60);

  if (holiday?.fullClose) {
    return {
      phase: "HOLIDAY_CLOSED",
      isMarketOpen: false,
      isRth: false,
      isHoliday: true,
      holidayName: holiday.name,
      badgeLabel: `CME Holiday Closed · ${holiday.name}`,
      shortLabel: "Holiday Closed",
      tone: "rose",
      countdownLabel: `Holiday hours (${holiday.name}) · Waiting for next RTH session`,
      referenceNote: `CME equity index futures are closed for ${holiday.name}. Replay tools remain available for offline study — live setups resume against the next 09:30 ET RTH Open.`,
      etClockText: et.text,
      etHour: et.hour,
      etMinute: et.minute,
      etSecond: et.second,
      etWeekday: et.weekday,
    };
  }

  if (isWeekend) {
    return {
      phase: "WEEKEND_CLOSED",
      isMarketOpen: false,
      isRth: false,
      isHoliday: false,
      holidayName: null,
      badgeLabel: "Weekend Closed (Reopens Sun 18:00 ET)",
      shortLabel: "Weekend Closed",
      tone: "amber",
      countdownLabel: "CME market closed · Reopens Sunday 18:00 ET",
      referenceNote:
        "CME equity index futures are closed for the weekend. Setups measure against Regular Trading Hours (09:30–16:00 ET) once the market reopens.",
      etClockText: et.text,
      etHour: et.hour,
      etMinute: et.minute,
      etSecond: et.second,
      etWeekday: et.weekday,
    };
  }

  if (holiday && !holiday.fullClose && holiday.earlyCloseMin !== null && mins >= holiday.earlyCloseMin) {
    const closeH = Math.floor(holiday.earlyCloseMin / 60);
    const closeM = holiday.earlyCloseMin % 60;
    const closeStr = `${pad2(closeH)}:${pad2(closeM)} ET`;
    return {
      phase: "HOLIDAY_EARLY_CLOSE",
      isMarketOpen: false,
      isRth: false,
      isHoliday: true,
      holidayName: holiday.name,
      badgeLabel: `Holiday Early Close · ${holiday.name} (Closed ${closeStr})`,
      shortLabel: "Holiday Closed",
      tone: "amber",
      countdownLabel: `Holiday hours (${holiday.name}) · Waiting for next RTH session`,
      referenceNote: `Holiday schedule (${holiday.name}): CME equity index futures halted early at ${closeStr}. Any live benchmark references the prior 09:30 ET RTH Open.`,
      etClockText: et.text,
      etHour: et.hour,
      etMinute: et.minute,
      etSecond: et.second,
      etWeekday: et.weekday,
    };
  }

  if (et.weekday >= 1 && et.weekday <= 4 && mins >= 17 * 60 && mins < 18 * 60) {
    return {
      phase: "DAILY_MAINTENANCE",
      isMarketOpen: false,
      isRth: false,
      isHoliday: false,
      holidayName: null,
      badgeLabel: "Daily Maintenance Halt (17:00–18:00 ET)",
      shortLabel: "Maintenance",
      tone: "amber",
      countdownLabel: "CME maintenance halt · Reopens 18:00 ET",
      referenceNote:
        "CME Globex is in its daily 60-minute settlement & maintenance halt. Core intraday setups measure against the 09:30–16:00 ET RTH Open.",
      etClockText: et.text,
      etHour: et.hour,
      etMinute: et.minute,
      etSecond: et.second,
      etWeekday: et.weekday,
    };
  }

  if (et.weekday >= 1 && et.weekday <= 5 && mins >= 9 * 60 + 30 && mins < 16 * 60) {
    const holidayTag = holiday ? ` · ${holiday.name} Early Close` : "";
    if (mins < 9 * 60 + 45) {
      return {
        phase: "RTH_OPENING_RANGE",
        isMarketOpen: true,
        isRth: true,
        isHoliday: Boolean(holiday),
        holidayName: holiday?.name ?? null,
        badgeLabel: `RTH Active · Opening Range (09:30–09:45 ET)${holidayTag}`,
        shortLabel: "RTH · Opening Range",
        tone: "emerald",
        countdownLabel: null,
        referenceNote:
          "Live RTH opening bell — building the 15m Opening Range, Initial Fair Price Anchor, and Volatility Bracket (25/38 vs 50/76).",
        etClockText: et.text,
        etHour: et.hour,
        etMinute: et.minute,
        etSecond: et.second,
        etWeekday: et.weekday,
      };
    }
    if (mins < 11 * 60) {
      return {
        phase: "RTH_MORNING",
        isMarketOpen: true,
        isRth: true,
        isHoliday: Boolean(holiday),
        holidayName: holiday?.name ?? null,
        badgeLabel: `RTH Active · Morning Prime (09:45–11:00 ET)${holidayTag}`,
        shortLabel: "RTH · Morning",
        tone: "emerald",
        countdownLabel: null,
        referenceNote:
          "Live RTH session — measuring against today's 09:30 ET Open, 15m ORB, and Session VWAP.",
        etClockText: et.text,
        etHour: et.hour,
        etMinute: et.minute,
        etSecond: et.second,
        etWeekday: et.weekday,
      };
    }
    if (mins < 14 * 60 + 30) {
      return {
        phase: "RTH_MIDDAY",
        isMarketOpen: true,
        isRth: true,
        isHoliday: Boolean(holiday),
        holidayName: holiday?.name ?? null,
        badgeLabel: `RTH Active · Midday (2×BOS Rule)${holidayTag}`,
        shortLabel: "RTH · Midday",
        tone: "emerald",
        countdownLabel: null,
        referenceNote:
          "Live RTH midday session — measuring against today's 09:30 ET Open & Session VWAP. Fair Price fades require double-BOS past 11:00 ET.",
        etClockText: et.text,
        etHour: et.hour,
        etMinute: et.minute,
        etSecond: et.second,
        etWeekday: et.weekday,
      };
    }
    return {
      phase: "RTH_AFTERNOON",
      isMarketOpen: true,
      isRth: true,
      isHoliday: Boolean(holiday),
      holidayName: holiday?.name ?? null,
      badgeLabel: `RTH Active · Afternoon / Close${holidayTag}`,
      shortLabel: "RTH · Afternoon",
      tone: "emerald",
      countdownLabel: null,
      referenceNote:
        "Live RTH afternoon session — measuring against today's 09:30 ET Open, 15m ORB, and Session VWAP before the 16:00 ET equity close.",
      etClockText: et.text,
      etHour: et.hour,
      etMinute: et.minute,
      etSecond: et.second,
      etWeekday: et.weekday,
    };
  }

  if (et.weekday >= 1 && et.weekday <= 5 && mins >= 8 * 60 + 30 && mins < 9 * 60 + 30) {
    return {
      phase: "PRE_MARKET_ETH",
      isMarketOpen: true,
      isRth: false,
      isHoliday: Boolean(holiday),
      holidayName: holiday?.name ?? null,
      badgeLabel: "Pre-Market ETH (09:30 Bell Upcoming)",
      shortLabel: "Pre-Market ETH",
      tone: "sky",
      countdownLabel: null,
      referenceNote:
        "Outside 09:30–16:00 ET Regular Trading Hours — ORB, Opening Drive & Fair Price strategies anchor at the 09:30 ET RTH Open.",
      etClockText: et.text,
      etHour: et.hour,
      etMinute: et.minute,
      etSecond: et.second,
      etWeekday: et.weekday,
    };
  }

  if (et.weekday >= 1 && et.weekday <= 5 && mins >= 16 * 60 && mins < 17 * 60) {
    return {
      phase: "POST_RTH_ETH",
      isMarketOpen: true,
      isRth: false,
      isHoliday: Boolean(holiday),
      holidayName: holiday?.name ?? null,
      badgeLabel: "After-Hours ETH (Post-16:00 Close)",
      shortLabel: "After-Hours ETH",
      tone: "sky",
      countdownLabel: null,
      referenceNote:
        "Outside 09:30–16:00 ET Regular Trading Hours — ORB, Opening Drive & Fair Price strategies measure against the 09:30 ET RTH Open.",
      etClockText: et.text,
      etHour: et.hour,
      etMinute: et.minute,
      etSecond: et.second,
      etWeekday: et.weekday,
    };
  }

  return {
    phase: "OVERNIGHT_GLOBEX",
    isMarketOpen: true,
    isRth: false,
    isHoliday: Boolean(holiday),
    holidayName: holiday?.name ?? null,
    badgeLabel: "Overnight Globex (After-Hours ETH)",
    shortLabel: "After-Hours ETH",
    tone: "sky",
    countdownLabel: null,
    referenceNote:
      "Outside 09:30–16:00 ET Regular Trading Hours — ORB, Opening Drive & Fair Price strategies measure against the 09:30 ET RTH Open.",
    etClockText: et.text,
    etHour: et.hour,
    etMinute: et.minute,
    etSecond: et.second,
    etWeekday: et.weekday,
  };
}
