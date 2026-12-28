import React, { useEffect } from "react";
import { appStore } from "@/app_store";
import { container } from "@/utils/mobx";
import { DashboardSectionStore, DashboardMode } from "./store";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { FileBrowser } from "@/components/FileBrowser";
import { ProgressBar } from "@/components/toolkit/ProgressBar";
import { TextInput } from "@/components/toolkit/TextInput";
import { RowMenu } from "@/components/TeamSettings/c.RowMenu";
import { projectSubtitle, removeMessage } from "@/utils/project_subtitle";
import { t } from "@/i18n";
import "./s.dashboard_section.css";


export const DashboardSection = container((props: {
    store: DashboardSectionStore;
}) => {
    const store = props.store;

    // Pick it then, so the page stays on New once that clone is aborted or has failed.
    const unpickedNew = store.isNewUnpicked;
    React.useEffect(() => {
        if (unpickedNew) store.setMode("new");
    }, [store, unpickedNew]);

    const connected = appStore.agent.isConnected;
    useEffect(() => {
        if (connected) void appStore.managedRemotes.load();
    }, [connected, store.managedUrls]);

    return (
        <div className="dashboard_section">
            <div className="dashboard_section__inner">
                <div className="dashboard_section__title">{t("dashboard_title")}</div>
                {store.error && store.mode !== "new" && (
                    <div className="dashboard_section__error" onClick={() => { if (window.getSelection()?.isCollapsed ?? true) store.dismissError(); }}>
                        <div>{store.error}</div>
                        {store.errorDetail && <div className="dashboard_section__error_detail">{store.errorDetail}</div>}
                    </div>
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
                                        <span className="dashboard_section__project_sub">{projectSubtitle(project)}</span>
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
                    <div className="dashboard_section__hint">{t("dashboard_clone_hint")}</div>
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
                            {store.cloneRunning ? t("dashboard_cloning") : t("dashboard_clone_btn")}
                        </button>
                    </div>
                    <div className="dashboard_section__clone_status">
                        {store.cloneRunning ? (
                            <div className="dashboard_section__progress">
                                <div className="dashboard_section__progress_head">
                                    <span className="dashboard_section__progress_label">
                                        {store.cloneStatusText}
                                        {store.cloneFraction !== null && ` ${Math.round(store.cloneFraction * 100)}%`}
                                    </span>
                                    <button
                                        className="dashboard_section__open_project_btn dashboard_section__open_project_btn--secondary dashboard_section__abort_btn"
                                        disabled={!store.job}
                                        onClick={store.cancelClone}
                                    >
                                        {t("dashboard_clone_abort")}
                                    </button>
                                </div>
                                <ProgressBar fraction={store.cloneFraction} />
                            </div>
                        ) : store.error && (
                            <div className="dashboard_section__error" onClick={() => { if (window.getSelection()?.isCollapsed ?? true) store.dismissError(); }}>
                                <div>{store.error}</div>
                                {store.errorDetail && <div className="dashboard_section__error_detail">{store.errorDetail}</div>}
                            </div>
                        )}
                    </div>

                    <div className="dashboard_section__subtitle">{t("dashboard_new_empty_title")}</div>
                    <TextInput
                        className="dashboard_section__clone_input"
                        testId="new-project-name"
                        placeholder={t("dashboard_new_empty_placeholder")}
                        value={store.newName}
                        onChange={store.changeNewName}
                        onEnter={store.createEmptyProject}
                        disabled={store.isBusy}
                    />
                    <div className="dashboard_section__clone dashboard_section__create_row">
                        {/* Kept in the layout, so Create does not move when a name is typed. A failed Create says why here. */}
                        <span className={`dashboard_section__clone_label dashboard_section__create_reason${store.createError ? " dashboard_section__create_reason--error" : store.newName.trim() ? " dashboard_section__create_reason--idle" : ""}`}>
                            {store.createError ?? t("dashboard_new_empty_need_name")}
                        </span>
                        <button
                            className="dashboard_section__open_project_btn dashboard_section__clone_btn"
                            data-testid="new-project-create"
                            disabled={!store.canCreate}
                            onClick={store.createEmptyProject}
                        >
                            {store.creating ? t("dashboard_new_empty_opening") : t("dashboard_new_empty_btn")}
                        </button>
                    </div>
                    <div className="dashboard_section__hint">{t("dashboard_new_empty_hint")}</div>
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
                        message={removeMessage(store.removing)}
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
