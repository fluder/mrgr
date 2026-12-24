import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import type { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { SettingRow } from "@/components/TeamSettings/c.SettingRow";
import { declOf, useDeclaration } from "@/components/TeamSettings/declaration";
import { t } from "@/i18n";
import { AUTOMATIC, type ProjectLinksStore } from "./links";

// "Other projects" of the project team dialog: the contact of this project and one switch (with its message limit)
// per project it can be linked to.
export const ProjectLinks = observer(function ProjectLinks(props: { team: ProjectTeamStore; links: ProjectLinksStore }) {
    const { team, links } = props;
    const urls = appStore.project.all.map(p => p.repo_url).filter((u): u is string => !!u);
    React.useEffect(() => { links.load(urls); }, [links, JSON.stringify(urls)]);
    const declared = declOf(useDeclaration(), "link_messages_limit");
    const rows = links.rows;
    // Whom "Automatic" resolves to is only known while it is in effect.
    const resolved = links.contact === AUTOMATIC && !team.picked_contact ? team.members.find(m => m.member_id === team.contact)?.name : undefined;
    const automatic = resolved ? t("team_links_contact_automatic_name").replace("{name}", resolved) : t("team_links_contact_automatic");

    return (
        <div className="activity_bar__settings_section" data-testid="project-links">
            <div className="activity_bar__settings_section_title">{t("team_links_title")}</div>
            {links.loadError && <div className="teams_settings__error">{links.loadError}</div>}
            {rows.length === 0 ? (
                links.linkable !== null && <div className="teams_settings__hint">{t("team_links_none")}</div>
            ) : (
                <>
                    <label className="teams_settings__field">
                        <span className="teams_settings__label">{t("team_links_contact")}</span>
                        <SelectInput className="teams_settings__select_input" testId="project-links-contact" value={links.contact}
                            onChange={v => v && links.setContact(v)}
                            options={[{ value: AUTOMATIC, title: automatic },
                                ...team.members.filter(m => m.on).map(m => ({ value: m.member_id, title: m.name }))]} />
                        {links.contactError && <span className="teams_settings__error">{links.contactError}</span>}
                    </label>
                    {rows.map(row => (
                        <div key={row.url} className="project_team_dialog__link" data-testid={`project-link-${row.name}`}>
                            <div className="project_team_dialog__link_head">
                                <label className="project_team_dialog__check">
                                    <input type="checkbox" checked={row.on} onChange={e => links.setOn(row.url, e.target.checked)} data-testid={`project-link-on-${row.name}`} />
                                    <span>{row.name}</span>
                                </label>
                                {(row.gone || row.on) && (
                                    <span className="teams_settings__hint">
                                        {row.gone ? t("team_links_gone") : t("team_links_contact_there").replace("{name}", row.contact ?? "—")}
                                    </span>
                                )}
                            </div>
                            {links.switchErrors[row.url] && <div className="teams_settings__error">{links.switchErrors[row.url]}</div>}
                            {row.on && (
                                <SettingRow decl={{ name: t("team_links_limit"), desc: "", unit: "" }} testId={`project-link-limit-${row.name}`}
                                    value={row.limit ?? Number(declared?.default ?? 6)} onChange={v => links.setLimit(row.url, v)} error={links.limitErrors[row.url]} />
                            )}
                        </div>
                    ))}
                </>
            )}
        </div>
    );
});
