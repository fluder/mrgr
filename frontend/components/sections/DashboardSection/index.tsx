import React from "react";
import { appStore } from "@/app_store";
import { container } from "@/utils/mobx";
import { DashboardSectionStore, DashboardMode } from "./store";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { FileBrowser } from "@/components/FileBrowser";
import { TextInput } from "@/components/toolkit/TextInput";
import { RowMenu } from "@/components/TeamSettings/c.RowMenu";
import { t } from "@/i18n";
import "./s.dashboard_section.css";


export const DashboardSection = container((props: {
    store: DashboardSectionStore;
}) => {
    const store = props.store;

    return (
        <div className="dashboard_section">
            <div className="dashboard_section__inner">
                <div className="dashboard_section__title">{t("dashboard_title")}</div>
                {store.error && (
                    <div className="dashboard_section__error" onClick={() => { if (window.getSelection()?.isCollapsed ?? true) store.dismissError(); }}>{store.error}</div>
                )}
                <div className="dashboard_section__modes">
                    {([
                        ["recent", t("dashboard_mode_recent")],
                        ["new", t("dashboard_mode_new")],
                        ["browse", t("dashboard_mode_browse")],
                    ] as [DashboardMode, string][]).map(([mode, label]) => (
                        <button
                            key={mode}
                            className={"dashboard_section__mode" + (store.mode === mode ? " dashboard_section__mode--active" : "")}
                            onClick={() => store.setMode(mode)}
                        >
                            {label}
                        </button>
                    ))}
                </div>

                {store.mode === "recent" && (store.projects.length === 0 ? (
                    <div className="dashboard_section__empty">{t("dashboard_empty")}</div>
                ) : (
                    <div className="dashboard_section__list">
                        {store.projects.map(project => (
                            <div key={project.id} className="dashboard_section__project_row">
                                <button
                                    className="dashboard_section__project"
                                    disabled={store.isBusy}
                                    onClick={() => store.selectProject(project.id)}
                                >
                                    <span className="dashboard_section__project_main">
                                        <span className="dashboard_section__project_name">{project.name}</span>
                                        <span className="dashboard_section__project_sub">{store.projectSubtitle(project)}</span>
                                    </span>
                                    {/* Always in the layout, so showing it moves nothing */}
                                    <span className={`dashboard_section__spinner${store.openingProjectId === project.id ? "" : " dashboard_section__spinner--idle"}`} />
                                    <span className={`dashboard_section__badge${store.isManaged(project) ? " dashboard_section__badge--managed" : ""}`}>
                                        {store.isManaged(project) ? t("dashboard_badge_managed") : t("dashboard_badge_folder")}
                                    </span>
                                </button>
                                <RowMenu
                                    items={[{ title: t("dashboard_delete"), value: "delete" }]}
                                    onSelect={() => store.askRemove(project)}
                                    disabled={store.isBusy}
                                />
                            </div>
                        ))}
                    </div>
                ))}

                {store.mode === "new" && <>
                    <div className="dashboard_section__subtitle">{t("dashboard_clone_title")}</div>
                    <TextInput
                        className="dashboard_section__clone_input"
                        placeholder={t("dashboard_clone_placeholder")}
                        value={store.cloneUrl}
                        onChange={store.changeCloneUrl}
                        onEnter={store.cloneRepository}
                        disabled={store.isBusy}
                    />
                    <div className="dashboard_section__clone">
                        <span className="dashboard_section__clone_label">{t("dashboard_clone_key")}</span>
                        <SelectInput
                            className="dashboard_section__clone_key"
                            value={store.effectiveCloneKey}
                            options={store.sshKeyOptions}
                            onChange={store.changeCloneKey}
                            isDisabled={store.isBusy || !appStore.agent.isConnected}
                        />
                        <button
                            className="dashboard_section__open_project_btn dashboard_section__clone_btn"
                            disabled={!store.canClone}
                            onClick={store.cloneRepository}
                        >
                            {store.cloning ? t("dashboard_cloning") : t("dashboard_clone_btn")}
                        </button>
                    </div>
                    <div className="dashboard_section__hint">{t("dashboard_clone_hint")}</div>
                </>}

                {store.mode === "browse" && <div className="dashboard_section__file_browser">
                    <FileBrowser
                        rootPath=""
                        sandbox={appStore.agent.session.root_sandbox ?? null}
                        onSelect={(path, isDir) => store.onFileBrowserSelect(path, isDir)}
                    />
                    {store.selectedIsDir && (
                        <div className="dashboard_section__folder_actions">
                            <button
                                className="dashboard_section__open_project_btn"
                                disabled={store.isBusy}
                                onClick={() => store.openSelectedAsProject()}
                            >
                                {t("dashboard_open_project")}
                            </button>
                            <button
                                className="dashboard_section__open_project_btn dashboard_section__open_project_btn--secondary"
                                disabled={store.isBusy}
                                onClick={() => store.openSelectedAsManaged()}
                            >
                                {t("dashboard_open_managed")}
                            </button>
                        </div>
                    )}
                </div>}

                {store.removing && (
                    <ConfirmDialog focusStart="cancel"
                        title={t("dashboard_remove_title")}
                        message={t("dashboard_remove_confirm").replace("{name}", store.removing.name)}
                        confirmLabel={t("dashboard_remove")}
                        danger
                        onConfirm={store.confirmRemove}
                        onCancel={store.cancelRemove}
                    />
                )}
            </div>
        </div>
    );
}, DashboardSectionStore);
