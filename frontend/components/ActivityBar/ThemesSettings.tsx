import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { useUnsavedCheck } from "@/components/toolkit/UnsavedGuard";
import { appStore } from "@/app_store";
import { themeColor } from "@/app_store/themes";
import { t } from "@/i18n";
import { ActivityBarStore } from "./store";
import { ThemeEditor } from "./ThemeEditor";
import "./s.themes.css";
import { Icon } from "@/components/toolkit/Icon";

// Settings > Appearance > Theme: built-in themes (read-only, can be duplicated) and own themes.
export const ThemesSettings = observer(function ThemesSettings(props: { store: ActivityBarStore }) {
    const store = props.store;
    // Custom themes live in the settings draft; unsaved ones must not be dropped silently.
    useUnsavedCheck(() => JSON.stringify(store.customThemes) !== JSON.stringify(appStore.account.settings?.custom_themes ?? []));

    const editing = store.editingTheme;
    const deleting = store.customThemes.find(c => c.id === store.deletingThemeId) ?? null;

    if (editing) return <ThemeEditor store={store} theme={editing} />;

    return <>
        <div className="activity_bar__theme_list">
            {store.themes.map(theme => (
                <div key={theme.id} className="themes__row">
                    <Clickable onClick={() => store.previewTheme(theme.id)}>
                        <button className={"activity_bar__theme_item themes__select" + (store.currentTheme === theme.id ? " active" : "")}>
                            <span className="activity_bar__theme_swatch" style={{ backgroundColor: theme.bg }}>
                                <span className="activity_bar__theme_swatch_accent" style={{ backgroundColor: theme.accent }} />
                            </span>
                            <span className="activity_bar__theme_name">{theme.name}</span>
                            {store.currentTheme === theme.id && <span className="activity_bar__theme_check"><Icon name="check" line /></span>}
                        </button>
                    </Clickable>
                    {store.canAddTheme && (
                        <Clickable onClick={() => store.duplicateTheme(theme.id)}>
                            <button className="themes__btn">{t("themes_duplicate")}</button>
                        </Clickable>
                    )}
                </div>
            ))}
        </div>
        {store.customThemes.length > 0 && <>
            <div className="themes__subtitle">{t("themes_own")}</div>
            <div className="activity_bar__theme_list">
                {store.customThemes.map(theme => (
                    <div key={theme.id} className="themes__row">
                        <Clickable onClick={() => store.previewTheme(theme.id)}>
                            <button className={"activity_bar__theme_item themes__select" + (store.currentTheme === theme.id ? " active" : "")}>
                                <span className="activity_bar__theme_swatch" style={{ backgroundColor: themeColor(theme, "bg") }}>
                                    <span className="activity_bar__theme_swatch_accent" style={{ backgroundColor: themeColor(theme, "accent") }} />
                                </span>
                                <span className="activity_bar__theme_name">{theme.name || t("themes_unnamed")}</span>
                                {store.currentTheme === theme.id && <span className="activity_bar__theme_check"><Icon name="check" line /></span>}
                            </button>
                        </Clickable>
                        <Clickable onClick={() => store.editTheme(theme.id)}>
                            <button className="themes__btn">{t("themes_edit")}</button>
                        </Clickable>
                        {store.canAddTheme && (
                            <Clickable onClick={() => store.duplicateTheme(theme.id)}>
                                <button className="themes__btn">{t("themes_duplicate")}</button>
                            </Clickable>
                        )}
                        <Clickable onClick={() => store.askDeleteTheme(theme.id)}>
                            <button className="themes__btn themes__btn--danger">{t("themes_delete")}</button>
                        </Clickable>
                    </div>
                ))}
            </div>
        </>}
        {deleting && (
            <ConfirmDialog focusStart="cancel"
                title={t("themes_delete_title")}
                message={t("themes_delete_message").replace("{name}", deleting.name)}
                confirmLabel={t("themes_delete")}
                danger
                onConfirm={() => store.deleteTheme(deleting.id)}
                onCancel={() => store.askDeleteTheme(null)}
            />
        )}
    </>;
});
