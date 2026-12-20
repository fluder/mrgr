import React from "react";
import { observer } from "mobx-react-lite";
import { Split, SplitPane } from "@/components/toolkit/Split";
import { ReviewSectionStore } from "./store";

interface Props {
    store: ReviewSectionStore;
    leftPane: React.ReactNode;
    rightPane: React.ReactNode;
}

// The split sizes are read here, not in the section: dragging the divider re-renders only this layout,
// the panes arrive as props and keep their element identity.
export const ReviewSplitLayout = observer(({ store, leftPane, rightPane }: Props) => (
    <Split
        split="vertical"
        sizes={store.splitSizes}
        onChange={(sizes: number[]) => store.setSplitSizes(sizes)}
        onDragEnd={() => store.commitSplitSizes()}
    >
        <SplitPane minSize={160} pinned>{leftPane}</SplitPane>
        <SplitPane minSize={200}>{rightPane}</SplitPane>
    </Split>
));
