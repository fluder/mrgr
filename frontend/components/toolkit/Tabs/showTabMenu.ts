import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";
import { t } from "@/i18n";

/** The menu of a tab: opened by right click or touch long press. */
export function showTabMenu(menu: ContextMenuStore, x: number, y: number, actions: {
    close: () => any;
    closeOthers: () => any;
    closeAll: () => any;
}) {
    menu.show(x, y, [
        { title: t("tabs_close_tab"), value: "close_tab" },
        { title: t("tabs_close_other_tabs"), value: "close_other_tabs" },
        { title: t("tabs_close_all_tabs"), value: "close_all_tabs" },
    ], (value: string) => {
        if (value === "close_tab") actions.close();
        else if (value === "close_other_tabs") actions.closeOthers();
        else if (value === "close_all_tabs") actions.closeAll();
    });
}
