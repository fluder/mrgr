import React from "react";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { BranchSelect } from "@/components/BranchSelect";
import { Accordion } from "@/components/toolkit/Accordion";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import { AgentChangesControls } from "@/components/sections/ReviewSection";
import { ReviewSectionStore } from "@/components/sections/ReviewSection/store";
import { ReviewSplitLayout } from "@/components/sections/ReviewSection/c.ReviewSplitLayout";
import { TeamChanges } from "./c.TeamChanges";
import { TeamSectionStore } from "./store";

// Same shape as the Review: the changes pane on the left, the board or task page on the right (desktop split);
// on a phone an accordion with the page and a separate Changes section. The Review's own store (same name)
// supplies the split sizes, the phone check and the changes state.
const WithReviewStore = container((props: { store: ReviewSectionStore; children: (store: ReviewSectionStore) => React.ReactNode }) => (
    <>{props.children(props.store)}</>
), ReviewSectionStore);

export const TeamLayout = observer(function TeamLayout(props: { store: TeamSectionStore; task: TeamTaskData | null; children: React.ReactNode }) {
    const { store, task, children } = props;
    return (
        <WithReviewStore name="review">
            {review => {
                const branchSelect = <BranchSelect enableTechDebt />;
                const changes = <TeamChanges store={review} task={task?.id} worktree={task ? task.worktree || "" : undefined} />;
                const main = <div className="team_section__main">{children}</div>;
                if (!review.isMobile) {
                    // The pane keeps the Review's header look (always open, like the Review's Agent changes section).
                    const pane = (
                        <div className="review_section__pane review_section__pane--sidebar">
                            <div className="review_section__pane_header">{branchSelect}</div>
                            <div className="review_section__mode_accordion">
                            <Accordion
                                items={[{
                                    header: t("review_mode_agent"),
                                    headerClassName: "review_section__mode_header",
                                    controls: <AgentChangesControls store={review} />,
                                    content: changes,
                                }]}
                                openIndex={0}
                            />
                            </div>
                        </div>
                    );
                    return <ReviewSplitLayout store={review} leftPane={pane} rightPane={main} />;
                }
                // Phone like the Review: the branch select in the open Changes header (portrait) or in a row above (landscape).
                return (
                    <div className="team_section__phone">
                        {review.isLandscape && <div className="branch_select_row">{branchSelect}</div>}
                    <Accordion
                        items={[
                            { header: t("team_section_page"), content: store.mobileIndex === 0 ? main : null },
                            { header: t("team_task_changes"), headerClassName: "review_section__mode_header", controls: <AgentChangesControls store={review} />, content: store.mobileIndex === 1 ? changes : null, headerSlot: !review.isLandscape && store.mobileIndex === 1 ? branchSelect : null },
                        ]}
                        openIndex={store.mobileIndex}
                        onOpenChange={(i: number) => store.setMobileIndex(i)}
                        direction={review.isLandscape ? "horizontal" : "vertical"}
                        collapsedAtBottom={appStore.settings.accordionCollapsedBottom}
                        swapWhenTwo
                    />
                    </div>
                );
            }}
        </WithReviewStore>
    );
});
