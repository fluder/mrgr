import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { AgentChanges } from "@/components/sections/ReviewSection";
import { ReviewSectionStore } from "@/components/sections/ReviewSection/store";

// The Review's agent changes pane in its own pane of the Team section. The store is the Review's own,
// so decisions, expansion and the open file are shared with the Review.
// With a task open the pane is scoped to its delivery (opened once when the task is opened, also when
// its page is already shown); without one it lists every delivery like the Review. A file moves the user
// on to the Review with it.
export const TeamChanges = observer(function TeamChanges(props: { store: ReviewSectionStore; task?: string; worktree?: string }) {
    const { store, task, worktree } = props;
    const requested = task !== undefined && appStore.state.teamChangesRequest?.task === task;
    React.useLayoutEffect(() => {
        if (task !== undefined && appStore.state.takeTeamChangesRequest(task) && worktree) store.showDelivery(worktree);
    }, [store, task, worktree, requested]);
    return (
        <div className="team_section__changes" data-testid="task-changes">
            <AgentChanges store={store} sessionId={task === undefined ? undefined : worktree}
                emptyText={task === undefined ? undefined : t("team_task_no_changes")} followActive={false} showState
                onOpenFile={() => appStore.state.requestSection("review")} />
        </div>
    );
});
