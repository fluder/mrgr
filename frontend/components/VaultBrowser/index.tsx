import React from "react";
import { runInAction } from "mobx";
import { observer } from "mobx-react-lite";
import { FileBrowser } from "@/components/FileBrowser";
import { ViewBanner } from "@/components/ViewBanner";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import "./s.vault_browser.css";

/** The vault file tree under the banner that leads back to the branch. Shared by the Code and
 *  Review sections; what a click or a context menu does is up to the section. */
export const VaultBrowser = observer((props: {
    activePath: string | null;
    onOpen: (path: string, isDir: boolean) => void;
    onContextMenu?: (path: string, isDir: boolean, x: number, y: number, loadedItemCount?: number | null) => void;
    onBackgroundContextMenu?: (x: number, y: number) => void;
    contextMenuTarget?: string | null;
    collapseRef?: React.MutableRefObject<(() => void) | null>;
}) => {
    // The vault is left for the branch, never for an overlay it may have been opened from.
    const backToBranch = () => runInAction(() => {
        appStore.overlay.reset();
        appStore.state.vaultMode = false;
    });

    return (
        <div className="vault_browser">
            <ViewBanner text={t("vault_banner")} onClick={backToBranch} />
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
        </div>
    );
});
