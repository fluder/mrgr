import React from "react";
import { container } from "@/utils/mobx";
import { TabsStore, Tab } from "./store";
import { Clickable } from "@/components/toolkit/Clickable";
import { TabList, TAB_ACTIVE_ATTR, TAB_REORDER_ATTR } from "./c.TabList";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { showTabMenu } from "./showTabMenu";
import "./s.tabs.css";
import { Icon } from "@/components/toolkit/Icon";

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
        showTabMenu(store.contextMenuStore, x, y, {
            close: () => store.closeTab(path),
            closeOthers: () => store.onTabCloseOthers(path),
            closeAll: () => store.onTabCloseAll(),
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
                                <span className="tabs__tab_close"><Icon name="x" line /></span>
                            </Clickable>
                        </div>
                    </Clickable>
                ))}
                </TabList>
            </div>
            <div className="tabs__content">
                {props.children}
            </div>
            <ContextMenu store={store.contextMenuStore} />
        </div>
    );
}, TabsStore);
