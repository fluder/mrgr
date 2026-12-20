import React from "react";
import { t, TranslationKey } from "@/i18n";
import { appStore } from "@/app_store";

// One shared clock for every "N minutes ago" text: a single interval, running only while some component
// uses it, ticking once a minute.
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setInterval> | null = null;
let minute = Math.floor(Date.now() / 60000);

function subscribe(fn: () => void): () => void {
    listeners.add(fn);
    if (timer === null) {
        minute = Math.floor(Date.now() / 60000);
        timer = setInterval(() => {
            minute = Math.floor(Date.now() / 60000);
            listeners.forEach(l => l());
        }, 60000);
    }
    return () => {
        listeners.delete(fn);
        if (!listeners.size && timer !== null) { clearInterval(timer); timer = null; }
    };
}

// Re-renders the component once a minute; returns the current time in ms.
export function useMinuteClock(): number {
    const [, setTick] = React.useState(minute);
    React.useEffect(() => subscribe(() => setTick(minute)), []);
    return Date.now();
}

const pad = (n: number) => String(n).padStart(2, "0");

function pluralKey(n: number): TranslationKey {
    const lang = appStore.settings.currentSettings?.language ?? "en";
    const cat = new Intl.PluralRules(lang === "ua" ? "uk" : lang).select(n);
    return cat === "one" ? "time_minutes_ago_one" : cat === "few" ? "time_minutes_ago_few" : "time_minutes_ago_many";
}

// "just now", "N minutes ago" (under an hour), "Today HH:MM", "Yesterday HH:MM", else "DD.MM.YYYY HH:MM"
// in the local time zone, 24 hours.
export function formatWhen(iso: string, now: number): string {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    const mins = Math.floor((now - d.getTime()) / 60000);
    if (mins < 1) return t("time_just_now");
    if (mins < 60) return t(pluralKey(mins)).replace("{n}", String(mins));
    const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diffDays = Math.round((day(new Date(now)) - day(d)) / 86400000);
    if (diffDays === 0) return `${t("time_today")} ${hm}`;
    if (diffDays === 1) return `${t("time_yesterday")} ${hm}`;
    return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} ${hm}`;
}
