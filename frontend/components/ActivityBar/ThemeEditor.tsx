import React, { useEffect, useState } from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { TextInput } from "@/components/toolkit/TextInput";
import { BUILTIN_THEME_COLORS, CustomTheme, MAX_THEME_NAME, TOKEN_GROUPS, isHexColor, themeColor } from "@/app_store/themes";
import { t } from "@/i18n";
import { ActivityBarStore } from "./store";
import { hexToHsl, hslToHex } from "./color";
import { Icon } from "@/components/toolkit/Icon";

// One token: swatch (opens H/S/L sliders, so no native colour input and no system keyboard), hex field, reset.
const ColorRow = observer(function ColorRow(props: { store: ActivityBarStore; theme: CustomTheme; token: string }) {
    const { store, theme, token } = props;
    const value = themeColor(theme, token);
    const changed = isHexColor(theme.colors[token] ?? "");
    const [text, setText] = useState(value);
    const [open, setOpen] = useState(false);
    useEffect(() => setText(value), [value]);

    const hex = text.startsWith("#") ? text : "#" + text;
    const invalid = !isHexColor(hex);
    const field = theme.id + ":" + token;
    useEffect(() => store.setThemeColorInvalid(field, invalid), [field, invalid]);
    useEffect(() => () => store.setThemeColorInvalid(field, false), [field]);

    const onText = (v: string) => {
        setText(v);
        const next = v.startsWith("#") ? v : "#" + v;
        if (isHexColor(next)) store.setThemeColor(theme.id, token, next);
    };
    const [h, s, l] = hexToHsl(value);
    const setHsl = (nh: number, ns: number, nl: number) => store.setThemeColor(theme.id, token, hslToHex(nh, ns, nl));

    return (
        <div className="theme_editor__row">
            <div className="theme_editor__row_main">
                <Clickable onClick={() => setOpen(!open)}>
                    <button className="theme_editor__swatch" style={{ backgroundColor: value }} aria-label={t("themes_pick")} />
                </Clickable>
                <span className={"theme_editor__label" + (changed ? " theme_editor__label--changed" : "")}>{t(("themes_token_" + token.replace(/-/g, "_")) as any)}</span>
                <TextInput className={"theme_editor__hex" + (invalid ? " theme_editor__hex--invalid" : "")} value={text} onChange={onText} />
                <Clickable onClick={() => store.resetThemeColor(theme.id, token)}>
                    <button className="themes__btn" disabled={!changed} title={BUILTIN_THEME_COLORS[theme.base]?.[token]}>{t("themes_reset")}</button>
                </Clickable>
            </div>
            {open && (
                <div className="theme_editor__sliders">
                    <input type="range" min={0} max={359} value={h} className="theme_editor__slider theme_editor__slider--hue"
                        onChange={e => setHsl(+e.target.value, s, l)} aria-label="H" />
                    <input type="range" min={0} max={100} value={s} className="theme_editor__slider"
                        style={{ background: `linear-gradient(to right, ${hslToHex(h, 0, l)}, ${hslToHex(h, 100, l)})` }}
                        onChange={e => setHsl(h, +e.target.value, l)} aria-label="S" />
                    <input type="range" min={0} max={100} value={l} className="theme_editor__slider"
                        style={{ background: `linear-gradient(to right, #000000, ${hslToHex(h, s, 50)}, #ffffff)` }}
                        onChange={e => setHsl(h, s, +e.target.value)} aria-label="L" />
                </div>
            )}
        </div>
    );
});

// Edits go to the settings draft: the app shows them live; Save in Settings keeps them.
export const ThemeEditor = observer(function ThemeEditor(props: { store: ActivityBarStore; theme: CustomTheme }) {
    const { store, theme } = props;
    return (
        <div className="theme_editor">
            <div className="theme_editor__head">
                <Clickable onClick={() => store.editTheme(null)}>
                    <button className="themes__btn"><Icon name="arrow-left" line /> {t("themes_back")}</button>
                </Clickable>
                <span className="theme_editor__base">{t("themes_based_on")} {store.themes.find(th => th.id === theme.base)?.name ?? theme.base}</span>
            </div>
            <div className="theme_editor__name">
                <span className="theme_editor__label">{t("themes_name")}</span>
                <TextInput value={theme.name} onChange={v => store.renameTheme(theme.id, v)} />
            </div>
            {theme.name.length >= MAX_THEME_NAME && <div className="theme_editor__hint">{t("themes_name_limit")}</div>}
            {TOKEN_GROUPS.map(group => (
                <div key={group.id} className="theme_editor__group">
                    <div className="theme_editor__group_title">{t(("themes_group_" + group.id) as any)}</div>
                    {group.tokens.map(token => <ColorRow key={token} store={store} theme={theme} token={token} />)}
                </div>
            ))}
        </div>
    );
});
