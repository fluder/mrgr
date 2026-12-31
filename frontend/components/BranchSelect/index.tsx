import { isImeKey } from "@/utils/ime";
import React, { useRef, useCallback, useEffect } from "react";
import { container } from "@/utils/mobx";
import { useAction } from "@/components/toolkit/InputProvider";
import { isTouchDevice } from "@/utils/device";

const IS_TOUCH = isTouchDevice();
import { Dialog } from "@/components/toolkit/Dialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { Clickable } from "@/components/toolkit/Clickable";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { ConfigureVaultModal } from "@/components/ConfigureVaultModal";
import { Icon } from "@/components/toolkit/Icon";
import { t } from "@/i18n";
import { BranchSelectStore } from "./store";
import "./s.branch_select.css";


export const BranchSelect = container((props: {
    store: BranchSelectStore,
}) => {
    const store = props.store;
    const triggerWrapRef = useRef<HTMLDivElement>(null);
    const actionsBtnRef = useRef<HTMLButtonElement>(null);

    const handleTriggerClick = useCallback(() => {
        const rect = triggerWrapRef.current?.getBoundingClientRect();
        store.toggleDropdown((rect?.bottom ?? 0) + 4, rect?.left ?? 0);
    }, []);

    const handleActionsClick = useCallback(() => {
        const rect = actionsBtnRef.current?.getBoundingClientRect();
        store.showActionsMenu(rect?.left ?? 0, (rect?.bottom ?? 0) + 4);
    }, []);

    const dropdownRef = useRef<HTMLDivElement>(null);

    // Put focus inside the dropdown when it opens so keys reach it: the search box on desktop,
    // the dropdown itself on touch (the on-screen keyboard opens only when the user taps the box).
    useEffect(() => {
        if (!store.isDropdownOpen) return;
        const dropdown = dropdownRef.current;
        if (!dropdown) return;
        const input = IS_TOUCH ? null : dropdown.querySelector<HTMLInputElement>("input");
        (input ?? dropdown).focus({ preventScroll: true });
    }, [store.isDropdownOpen]);

    const handleDropdownKeyDown = useCallback((e: React.KeyboardEvent) => {
        if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            store.closeDropdown();
        } else if (e.key === "Enter" && !isImeKey(e) && e.target instanceof HTMLInputElement) {
            const first = store.filteredBranches[0];
            if (first !== undefined) {
                e.preventDefault();
                e.stopPropagation();
                store.selectBranch(first);
            }
        }
    }, []);

    useAction('branch-select', 'close-dropdown', store.closeDropdown, []);

    if (!store.isValidContainer) {
        return null;
    }

    const displayLabel = store.vaultSelected
        ? t("review_vault")
        : store.overlayName
            ? `${store.currentBranch ?? t("review_no_branch")}:${store.overlayName}`
            : (store.currentBranch ?? t("review_no_branch"));

    return (
        <div className="branch_select">
            <span className="branch_select__icon"><Icon name="branch" line /></span>

            <div ref={triggerWrapRef} className="branch_select__trigger_wrap">
                <div className={"branch_select__trigger" + (store.isLoadingChanges ? " branch_select__trigger--disabled" : "")} onClick={handleTriggerClick}>
                    <span className="branch_select__trigger_label">{displayLabel}</span>
                    {!store.vaultSelected && store.ahead > 0 && (
                        <span className="branch_select__divergence" title={t("review_commits_ahead")}>
                            <Icon name="arrow-up" line />{store.ahead}
                        </span>
                    )}
                    {!store.vaultSelected && store.behind > 0 && (
                        <span className="branch_select__divergence" title={t("review_commits_behind")}>
                            <Icon name="arrow-down" line />{store.behind}
                        </span>
                    )}
                    <span className="branch_select__trigger_arrow"><Icon name="chevron-down" line /></span>
                </div>

                {store.isDropdownOpen && (
                    <>
                        <div className="branch_select__backdrop" onClick={store.closeDropdown} />
                        <div
                                ref={dropdownRef}
                                tabIndex={-1}
                                onKeyDown={handleDropdownKeyDown}
                                className="branch_select__dropdown"
                                data-input-component="branch-select"
                                data-input-focus="move"
                                style={IS_TOUCH
                                    ? { top: store.dropdownTop }
                                    : { top: store.dropdownTop, left: store.dropdownLeft }
                                }
                            >
                            <div className="branch_select__search_wrap">
                                <TextInput
                                    placeholder={t("review_branch_search_placeholder")}
                                    value={store.searchText}
                                    onChange={store.changeSearchText}
                                    autoFocus
                                />
                            </div>
                            <div className="branch_select__list">
                                {store.filteredBranches.map(branch => {
                                    const isCurrent = !store.vaultSelected && store.currentBranch === branch;
                                    return (
                                        <React.Fragment key={branch}>
                                            <div
                                                className={`branch_select__option${isCurrent && store.overlayName === null ? " active" : ""}`}
                                                onClick={() => store.selectBranch(branch)}
                                            >
                                                {branch}
                                            </div>
                                            {isCurrent && store.deliveries.map(d => (
                                                <React.Fragment key={d.sessionId}>
                                                    <div
                                                        className={`branch_select__option branch_select__option--child${store.isOverlayActive(d.sessionId) ? " active" : ""}`}
                                                        onClick={() => store.selectOverlay(d.sessionId)}
                                                    >
                                                        {d.name}
                                                    </div>
                                                    {d.changes.filter(c => c.change_id === store.activeChangeId).map(c => (
                                                        <div
                                                            key={c.change_id}
                                                            className="branch_select__option branch_select__option--grandchild active"
                                                            onClick={() => store.selectOverlay(d.sessionId, c.change_id)}
                                                        >
                                                            {c.change_id.slice(0, 8)}
                                                        </div>
                                                    ))}
                                                </React.Fragment>
                                            ))}
                                        </React.Fragment>
                                    );
                                })}
                                {store.filteredBranches.length === 0 && store.searchText && (
                                    <div className="branch_select__no_results">
                                        {t("review_branch_no_results")}
                                    </div>
                                )}
                            </div>
                            <div className="branch_select__divider" />
                            <div
                                className={`branch_select__option branch_select__option--vault${store.vaultSelected ? " active" : ""}`}
                                onClick={store.selectVault}
                            >
                                {t("review_vault")}
                            </div>
                            <div className="branch_select__divider" />
                            <div
                                className="branch_select__option branch_select__option--create"
                                onClick={store.openDialog}
                            >
                                + {t("review_new_branch_option")}
                            </div>
                        </div>
                    </>
                )}
            </div>

            {store.vaultSelected ? (
                <button
                    className="branch_select__actions_btn"
                    title={t("vault_configure_modal_title")}
                    aria-label={t("vault_configure_modal_title")}
                    onClick={store.openVaultSettings}
                ><Icon name="gear" /></button>
            ) : store.isBusy ? (
                <span className="branch_select__actions_btn branch_select__actions_btn--busy">
                    <span className="branch_select__actions_spinner" />
                </span>
            ) : (
                <button
                    ref={actionsBtnRef}
                    className="branch_select__actions_btn"
                    title={t("review_actions_btn")}
                    onClick={handleActionsClick}
                ><Icon name="more" line /></button>
            )}
            <ContextMenu store={store.actionsMenuStore} options={store.actionsMenuStore.options ?? []} />

            {store.vaultSettingsOpen && store.project && (
                <ConfigureVaultModal
                    project={store.project}
                    activeId={store.vaultSettingsId}
                    onActiveIdChange={store.selectVaultSettings}
                    onClose={store.closeVaultSettings}
                />
            )}

            {store.resetDialogOpen && (
                <ConfirmDialog focusStart="cancel"
                    title={t("review_reset_title")}
                    message={t("review_reset_confirm")}
                    confirmLabel={t("review_reset_btn")}
                    danger
                    onConfirm={store.confirmReset}
                    onCancel={store.cancelReset}
                />
            )}

            {store.showDialog && (
                <Dialog
                    title={t("review_new_branch_dialog_title")}
                    onClose={store.closeDialog}
                >
                    <TextInput
                        className="branch_select__input"
                        placeholder={t("review_new_branch_placeholder")}
                        value={store.newBranchName}
                        autoFocus
                        onChange={store.changeBranchName}
                        onEnter={store.createBranch}
                    />
                    <Clickable onClick={store.createBranch}>
                        <button data-dialog-button="main" className="branch_select__create_btn" disabled={!store.newBranchName.trim()}>
                            {t("review_create_branch")}
                        </button>
                    </Clickable>
                </Dialog>
            )}

            {store.confirmBranch && (
                <Dialog
                    title={t("review_switch_branch_title")}
                    onClose={store.cancelConfirm}
                >
                    <div className="branch_select__confirm_actions">
                        <Clickable onClick={store.confirmCheckout}>
                            <button data-dialog-button="main" className="branch_select__confirm_btn branch_select__confirm_btn--primary">
                                {t("review_switch_branch_switch_btn")} "{store.confirmBranch}"
                            </button>
                        </Clickable>
                        <Clickable onClick={store.confirmCheckoutCurrent}>
                            <button className="branch_select__confirm_btn branch_select__confirm_btn--secondary">
                                {t("review_switch_branch_checkout_current_btn")} ({store.currentBranch})
                            </button>
                        </Clickable>
                    </div>
                </Dialog>
            )}
        </div>
    );
}, BranchSelectStore);
