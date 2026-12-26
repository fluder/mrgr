import React, { useMemo, useState } from "react";
import { observer } from "mobx-react-lite";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { Clickable } from "@/components/toolkit/Clickable";
import type { TechDebtContextStore } from "@/app_store/agent";
import type { TechDebtItemData } from "@/app_store/agent/TechDebtItem.generated";
import { t } from "@/i18n";
import "./s.tech_debt_pane.css";
import { TextInput } from "@/components/toolkit/TextInput";

/** List of the project's tech debt items grouped by file; shown in place of the file tree. */
export const TechDebtPane = observer((props: {
    techDebt: TechDebtContextStore;
    onOpen: (file: string, line: number) => void;
    onEdit: (item: TechDebtItemData) => void;
}) => {
    const { techDebt } = props;
    const [filter, setFilter] = useState("");
    const [toRemove, setToRemove] = useState<TechDebtItemData | null>(null);
    const [actionError, setActionError] = useState<string | null>(null);

    const items = techDebt.items;
    const groups = useMemo(() => {
        const q = filter.trim().toLowerCase();
        const byFile = new Map<string, TechDebtItemData[]>();
        for (const item of items) {
            if (q && !item.description.toLowerCase().includes(q) && !item.file.toLowerCase().includes(q)) continue;
            const list = byFile.get(item.file);
            if (list) list.push(item);
            else byFile.set(item.file, [item]);
        }
        return Array.from(byFile.entries());
    }, [items, filter]);

    const refresh = () => {
        setActionError(null);
        techDebt.refresh().catch((e: any) => setActionError(e?.message ?? String(e)));
    };

    const confirmRemove = () => {
        const item = toRemove;
        setToRemove(null);
        if (!item) return;
        setActionError(null);
        techDebt.remove_item(item.id).catch((e: any) => setActionError(e?.message ?? String(e)));
    };

    const error = actionError ?? techDebt.error;

    return (
        <div className="tech_debt_pane">
            <div className="tech_debt_pane__toolbar">
                <TextInput
                    className="tech_debt_pane__filter"
                    placeholder={t("tech_debt_filter_placeholder")}
                    value={filter}
                    onChange={setFilter}
                />
                <Clickable onClick={refresh}>
                    <button className="tech_debt_pane__icon_btn" title={t("tech_debt_refresh")} disabled={techDebt.is_scanning}>
                        {techDebt.is_scanning ? <span className="tech_debt_pane__spinner" /> : "⟳"}
                    </button>
                </Clickable>
            </div>
            <div className="tech_debt_pane__meta">
                {t("tech_debt_count").replace("{count}", String(items.length))}
            </div>
            {error && <div className="tech_debt_pane__error">{error}</div>}
            <div className="tech_debt_pane__list">
                {groups.length === 0 && !techDebt.is_scanning && (
                    <div className="tech_debt_pane__hint">{t("tech_debt_empty")}</div>
                )}
                {groups.map(([file, fileItems]) => (
                    <div key={file} className="tech_debt_pane__group">
                        <div className="tech_debt_pane__file" title={file} onClick={() => props.onOpen(file, 0)}>
                            <span className="tech_debt_pane__file_icon" />
                            <span className="tech_debt_pane__file_name">{file.split("/").pop()}</span>
                            <span className="tech_debt_pane__file_dir">{file.split("/").slice(0, -1).join("/")}</span>
                            <span className="tech_debt_pane__badge">{fileItems.length}</span>
                        </div>
                        {fileItems.map(item => (
                            <div
                                key={item.id}
                                className="tech_debt_pane__item"
                                title={item.description}
                                onClick={() => props.onOpen(item.file, item.line)}
                            >
                                <span className="tech_debt_pane__line">{item.line > 0 ? item.line : t("tech_debt_whole_file")}</span>
                                <span className={"tech_debt_pane__tag tech_debt_pane__tag--" + item.tag.toLowerCase()}>{item.tag}</span>
                                <span className="tech_debt_pane__description">{item.description}</span>
                                <span className="tech_debt_pane__actions" onClick={e => e.stopPropagation()}>
                                    <button className="tech_debt_pane__icon_btn" title={t("tech_debt_edit_title")} onClick={() => props.onEdit(item)}>✎</button>
                                    <button className="tech_debt_pane__icon_btn" title={t("tech_debt_remove_title")} onClick={() => setToRemove(item)}>✕</button>
                                </span>
                            </div>
                        ))}
                    </div>
                ))}
            </div>
            {toRemove && (
                <ConfirmDialog focusStart="cancel"
                    title={t("tech_debt_remove_title")}
                    message={t("tech_debt_remove_confirm").replace("{file}", toRemove.file)}
                    confirmLabel={t("tech_debt_remove_btn")}
                    danger
                    onConfirm={confirmRemove}
                    onCancel={() => setToRemove(null)}
                />
            )}
        </div>
    );
});
