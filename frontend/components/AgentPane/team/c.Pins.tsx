// The pinned messages of a member chat, bound to the page's stores.
import React from "react";
import { observer } from "mobx-react-lite";
import { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import { t } from "@/i18n";
import { markdownPreviewText } from "@/utils/plain_text";
import { AgentPaneStore } from "../store";
import { PinBar, PinButton, PinError } from "../pins";
import { MAX_PINS, shownPin } from "../pins/model";

const unpin = (store: AgentPaneStore, memberId: string, n: number) =>
    store.pins.change(memberId, false, () => store.team!.unpin_message(memberId, n));

const isPinned = (member: ProjectMemberStore, id: string) => !!member.pins?.some(p => p.id === id);

// The pin button of a message; none for a message without a number, which cannot be pinned.
export const MessagePinButton = observer(function MessagePinButton(props: { store: AgentPaneStore; member: ProjectMemberStore; message: TeamMessageData }) {
    const { store, member, message } = props;
    const { n } = message;
    if (n === null) return null;
    const id = member.member_id;
    const pinned = isPinned(member, message.id);
    const press = () => {
        if (pinned) unpin(store, id, n);
        else if ((member.pins?.length ?? 0) >= MAX_PINS) store.pins.refuse(id, t("team_pin_limit").replace("{n}", String(MAX_PINS)));
        else store.pins.change(id, true, () => store.team!.pin_message(id, n));
    };
    return <PinButton pinned={pinned} onPress={press} />;
});

export const MemberPins = observer(function MemberPins(props: { store: AgentPaneStore; member: ProjectMemberStore }) {
    const { store, member } = props;
    const id = member.member_id;
    const shown = shownPin(member.pins ?? [], store.pins.shownFrom(id));
    if (!shown) return null;
    return (
        <PinBar loading={store.pins.seeking?.memberId === id && !store.pins.seeking.context} text={markdownPreviewText(shown.pin.text, true) || shown.pin.text} index={shown.index} total={member.pins.length}
                onPress={() => {
                    store.questions.closeList();  // it would cover the message
                    store.pins.press(id, shown.pin.id, shown.pin.n, shown.older?.n ?? null);
                }} />
    );
});

export const MemberPinError = observer(function MemberPinError(props: { store: AgentPaneStore; member: ProjectMemberStore }) {
    const { store, member } = props;
    const id = member.member_id;
    const failure = store.pins.errorOf(id);
    if (!failure) return null;
    const { lost } = failure;
    const pinned = lost !== null && member.pins?.some(p => p.n === lost);
    return <PinError text={failure.text} onUnpin={pinned ? () => unpin(store, id, lost!) : undefined} />;
});
