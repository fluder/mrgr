import React, { useState } from "react";
import { observer } from "mobx-react-lite";
import { FileBrowser } from "@/components/FileBrowser";
import { ConfigureVaultModal } from "@/components/ConfigureVaultModal";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import "./s.vault_browser.css";

/** The vault file tree with the "configure vault" banner and its modal. Shared by the Code and
 *  Review sections; what a click or a context menu does is up to the section. */
export const VaultBrowser = observer((props: {
    activePath: string | null;
    onOpen: (path: string, isDir: boolean) => void;
    onContextMenu?: (path: string, isDir: boolean, x: number, y: number, loadedItemCount?: number | null) => void;
    onBackgroundContextMenu?: (x: number, y: number) => void;
    contextMenuTarget?: string | null;
    collapseRef?: React.MutableRefObject<((maxDepth: number) => void) | null>;
}) => {
    const [showModal, setShowModal] = useState(false);
    const [activeId, setActiveId] = useState<string | null>(null);
    const project = appStore.agent.session.project;

    return (
        <div className="vault_browser">
            <div className="vault_browser__tree">
                <FileBrowser
                    key="vault"
                    mode="tree"
                    overlayAware={false}
                    clickMode="single"
                    rootPath=""
                    sandbox={appStore.agent.session.vault_sandbox ?? null}
                    activePath={props.activePath}
                    onOpen={props.onOpen}
                    onContextMenu={props.onContextMenu}
                    onBackgroundContextMenu={props.onBackgroundContextMenu}
                    contextMenuTarget={props.contextMenuTarget}
                    collapseRef={props.collapseRef}
                />
            </div>
            <button className="vault_browser__configure" onClick={() => setShowModal(true)}>
                {t("vault_configure_banner")}
            </button>
            {showModal && project && (
                <ConfigureVaultModal
                    project={project}
                    activeId={activeId}
                    onActiveIdChange={setActiveId}
                    onClose={() => setShowModal(false)}
                />
            )}
        </div>
    );
});
