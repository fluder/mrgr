import React from "react";
import { container } from "@/utils/mobx";
import { TabsStore, Tab } from "./store";
import { Clickable } from "@/components/toolkit/Clickable";
import { TabList, TAB_ACTIVE_ATTR, TAB_REORDER_ATTR } from "./c.TabList";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { t } from "@/i18n";
import "./s.tabs.css";

export const Tabs = container((props: {
    store: TabsStore;
    tabs: Tab[];
    activeTabPath: string | null;
    onTabChange?: (path: string) => any;
    onTabClose?: (path: string) => any;
    onTabCloseAll?: () => any;
    onTabCloseOthers?: (path: string) => any;
    onTabReorder?: (fromIndex: number, toIndex: number) => any;
    leftSlot?: React.ReactNode;
    children?: React.ReactNode;
}) => {
    const store = props.store;

    const showContextMenu = (path: string, x: number, y: number) => {
        store.contextMenuStore.show(x, y, [
            { title: t("tabs_close_tab"), value: "close_tab" },
            { title: t("tabs_close_other_tabs"), value: "close_other_tabs" },
            { title: t("tabs_close_all_tabs"), value: "close_all_tabs" },
        ], (value: string) => {
            if (value === "close_tab") store.closeTab(path);
            else if (value === "close_other_tabs") store.onTabCloseOthers(path);
            else if (value === "close_all_tabs") store.onTabCloseAll();
        });
    };

    return (
        <div className="tabs">
            <div className="tabs__bar">
                {props.leftSlot}
                <TabList
                    className="tabs__tab_list"
                    activeKey={store.activeTabPath}
                    onReorder={props.onTabReorder ? (_, from, to) => store.onTabReorder(from, to) : undefined}
                    onHoldRelease={(_, index, x, y) => showContextMenu(store.tabs[index].path, x, y)}
                >
                {store.tabs.map(tab => (
                    <Clickable key={tab.path} onClick={() => store.selectTab(tab.path)}>
                        <div
                            className={"tabs__tab" + (store.activeTabPath === tab.path ? " active" : "")}
                            {...(store.activeTabPath === tab.path ? { [TAB_ACTIVE_ATTR]: "" } : {})}
                            {...{ [TAB_REORDER_ATTR]: "file" }}
                            onContextMenu={(e) => { e.preventDefault(); showContextMenu(tab.path, e.clientX, e.clientY); }}
                        >
                            <span className="tabs__tab_label">{tab.label}</span>
                            <Clickable stopPropagation onClick={() => store.closeTab(tab.path)}>
                                <span className="tabs__tab_close">×</span>
                            </Clickable>
                        </div>
                    </Clickable>
                ))}
                </TabList>
            </div>
            <div className="tabs__content">
                {props.children}
            </div>
            <ContextMenu store={store.contextMenuStore} options={[]} />
        </div>
    );
}, TabsStore);
