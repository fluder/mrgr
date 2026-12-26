import React from "react";
import { observer } from "mobx-react-lite";
import { Dialog } from "@/components/toolkit/Dialog";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { Clickable } from "@/components/toolkit/Clickable";
import { CodeSectionStore } from "./store";
import { t } from "@/i18n";

export const FileContextMenuDialogs = observer(({ store }: { store: CodeSectionStore }) => (
    <>
        {store.deleteConfirmPath && (
            <ConfirmDialog focusStart="cancel"
                title={t("file_delete_title")}
                message={t("file_delete_confirm").replace("{path}", store.deleteConfirmPath.split("/").filter(Boolean).pop() ?? store.deleteConfirmPath)}
                confirmLabel={t("file_delete_btn")}
                danger
                onConfirm={() => store.deleteFile()}
                onCancel={() => store.cancelDelete()}
            />
        )}
        {store.deleteFolderPath && (() => {
            const name = store.deleteFolderPath.split("/").filter(Boolean).pop() ?? store.deleteFolderPath;
            const unsaved = store.deleteFolderUnsavedPaths;
            return (
                <ConfirmDialog focusStart="cancel"
                    title={t("file_delete_folder_title")}
                    message={<>
                        {store.deleteFolderItemCount === null
                            ? t("file_delete_folder_confirm_all").replace("{name}", name)
                            : store.deleteFolderItemCount === 0
                            ? t("file_delete_folder_confirm_empty").replace("{name}", name)
                            : t(store.deleteFolderItemCount === 1 ? "file_delete_folder_confirm_one" : "file_delete_folder_confirm_many").replace("{name}", name).replace("{count}", String(store.deleteFolderItemCount))}
                        {unsaved.length > 0 && (<>
                            <br />{t("file_delete_folder_unsaved")}
                            {unsaved.map(p => <React.Fragment key={p}><br />{p}</React.Fragment>)}
                        </>)}
                        {store.deleteFolderError && (
                            <span className="code_section__dialog_error" role="alert" style={{ display: "block" }}>{store.deleteFolderError}</span>
                        )}
                    </>}
                    confirmLabel={store.isDeletingFolder ? "..." : t("file_delete_btn")}
                    danger
                    onConfirm={() => store.deleteFolder()}
                    onCancel={() => store.cancelDeleteFolder()}
                />
            );
        })()}
        {store.fileError && (
            <Dialog title={t("file_error_title")} onClose={() => store.dismissFileError()}>
                <p className="code_section__file_error">{store.fileError}</p>
                <div style={{ display: "flex", justifyContent: "flex-end", marginTop: "0.75rem" }}>
                    <Clickable onClick={() => store.dismissFileError()}>
                        <button data-dialog-button="main" className="code_section__dialog_btn code_section__dialog_btn--primary">{t("file_error_ok")}</button>
                    </Clickable>
                </div>
            </Dialog>
        )}
        {store.renamePath && (
            <Dialog title={t("file_rename_title")} onClose={() => store.cancelRename()}>
                <TextInput
                    className="code_section__rename_input"
                    value={store.renameValue}
                    autoFocus
                    submitOnEnter
                    onChange={(v: string) => store.setRenameValue(v)}
                    onEnter={() => store.submitRename()}
                    placeholder={t("file_rename_placeholder")}
                />
                {store.renameError && (
                    <div className="code_section__dialog_error" role="alert">{store.renameError}</div>
                )}
                <div style={{ display: "flex", gap: "0.5rem", justifyContent: "flex-end", marginTop: "0.75rem" }}>
                    <Clickable onClick={() => store.cancelRename()}>
                        <button className="code_section__dialog_btn">{t("settings_cancel")}</button>
                    </Clickable>
                    <Clickable onClick={() => store.submitRename()}>
                        <button data-dialog-button="main"
                            className="code_section__dialog_btn code_section__dialog_btn--primary"
                            disabled={store.isRenaming}
                        >
                            {store.isRenaming ? "..." : t("file_rename_btn")}
                        </button>
                    </Clickable>
                </div>
            </Dialog>
        )}
        {store.createFolderParentPath !== null && (
            <Dialog title={t("file_create_folder_title")} onClose={() => store.cancelCreateFolder()}>
                <TextInput
                    className="code_section__rename_input"
                    value={store.createFolderName}
                    autoFocus
                    submitOnEnter
                    onChange={(v: string) => store.setCreateFolderName(v)}
                    onEnter={() => store.submitCreateFolder()}
                    placeholder={t("file_create_folder_placeholder")}
                />
                {store.createFolderError && (
                    <div className="code_section__dialog_error" role="alert">{store.createFolderError}</div>
                )}
                <div style={{ display: "flex", gap: "0.5rem", justifyContent: "flex-end", marginTop: "0.75rem" }}>
                    <Clickable onClick={() => store.cancelCreateFolder()}>
                        <button className="code_section__dialog_btn">{t("settings_cancel")}</button>
                    </Clickable>
                    <Clickable onClick={() => store.submitCreateFolder()}>
                        <button data-dialog-button="main"
                            className="code_section__dialog_btn code_section__dialog_btn--primary"
                            disabled={store.isCreatingFolder}
                        >
                            {store.isCreatingFolder ? "..." : t("file_create_folder_btn")}
                        </button>
                    </Clickable>
                </div>
            </Dialog>
        )}
        {store.createFileParentPath !== null && (
            <Dialog title={t("file_create_file_title")} onClose={() => store.cancelCreateFile()}>
                <TextInput
                    className="code_section__rename_input"
                    value={store.createFileName}
                    autoFocus
                    submitOnEnter
                    onChange={(v: string) => store.setCreateFileName(v)}
                    onEnter={() => store.submitCreateFile()}
                    placeholder={t("file_create_file_placeholder")}
                />
                {store.createFileError && (
                    <div className="code_section__dialog_error" role="alert">{store.createFileError}</div>
                )}
                <div style={{ display: "flex", gap: "0.5rem", justifyContent: "flex-end", marginTop: "0.75rem" }}>
                    <Clickable onClick={() => store.cancelCreateFile()}>
                        <button className="code_section__dialog_btn">{t("settings_cancel")}</button>
                    </Clickable>
                    <Clickable onClick={() => store.submitCreateFile()}>
                        <button data-dialog-button="main"
                            className="code_section__dialog_btn code_section__dialog_btn--primary"
                            disabled={store.isCreatingFile}
                        >
                            {store.isCreatingFile ? "..." : t("file_create_file_btn")}
                        </button>
                    </Clickable>
                </div>
            </Dialog>
        )}
    </>
));
