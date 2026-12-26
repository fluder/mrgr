import React from "react";
import { Icon } from "@/components/toolkit/Icon";
import { t } from "@/i18n";
import type { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import type { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import "./s.outside.css";

// Messages from outside (a Telegram person, another project) and the answers to them sit in a slightly lighter block
// under a line naming the place; messages of one place that follow each other share the block. Each stays a row of the
// list, and nothing in a row's layout depends on the rows after it: a message joining a block moves nothing.

// Where a message came from or goes to: "tg" (all Telegram people are one place), a project's party, or null.
function placeOf(m: TeamMessageData | undefined): string | null {
    const party = m && [m.sender, m.recipient].find(p => p.startsWith("tg:") || p.startsWith("project:"));
    return !party ? null : party.startsWith("tg:") ? "tg" : party;
}

// The row's classes, and the line over it when it begins a block.
export function outsideBlock(team: ProjectTeamStore, rows: TeamMessageData[], index: number) {
    const place = placeOf(rows[index]);
    if (!place) return { className: undefined, line: null };
    const first = placeOf(rows[index - 1]) !== place;
    const joined = placeOf(rows[index + 1]) === place;
    const name = team.project_names?.[place];
    const text = place === "tg" ? "Telegram" : name ? t("team_place_project").replace("{name}", name) : t("team_other_project");
    return {
        className: `member_view__outside${first ? " member_view__outside--first" : ""}${joined ? " member_view__outside--joined" : ""}`,
        line: first ? (
            <span className="member_view__place" data-testid="member-chat-place">
                <Icon name={place === "tg" ? "paperPlane" : "link"} size={0.75} />
                <span className="member_view__place_name" title={text}>{text}</span>
            </span>
        ) : null,
    };
}
