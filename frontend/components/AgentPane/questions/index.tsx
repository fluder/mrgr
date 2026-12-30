import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { DismissBackdrop } from "@/components/toolkit/DismissBackdrop";
import { Icon } from "@/components/toolkit/Icon";
import { Markdown } from "@/components/toolkit/Markdown";
import { t } from "@/i18n";
import { QuestionData } from "@/app_store/agent/Question.generated";
import { advisedAnswer } from "./model";
import { Folded, HoldBelow } from "../c.Folded";
import "./s.questions.css";

// A question with its quote-like edge. `question` is set while it is open; answered it is the text alone, folded.
export function QuestionBlock(props: {
    text: string;
    question: QuestionData | null;
    disabled?: boolean;
    onAnswer: (answer: string) => void;
    onReply: () => void;
    onShow?: () => void;  // in the waiting list: to the question's place in the chat
}) {
    const { question } = props;
    const advised = question ? advisedAnswer(question) : -1;
    const button = (label: string, onClick: () => void, kind = "", key?: number) => (
        <Clickable key={key} onClick={onClick}>
            <button className={`question__btn${kind}`} disabled={props.disabled}>{label}</button>
        </Clickable>
    );
    return (
        <HoldBelow answered={!question}>
            <div className="question" data-testid="question">
                <div className="question__text">
                    {question && <span className="question__dot" />}
                    {question ? <Markdown text={props.text} />
                        : <Folded part="question" text={props.text}><Markdown text={props.text} /></Folded>}
                    {props.onShow && (
                        <Clickable onClick={props.onShow}>
                            <button type="button" className="question__show" title={t("waiting_show")} aria-label={t("waiting_show")}
                                    data-testid="question-show" data-keeps-keyboard>
                                <Icon name="in-chat" />
                            </button>
                        </Clickable>
                    )}
                </div>
                {question && <>
                    {question.advice && <div className="question__advice">{question.advice}</div>}
                    <div className="question__actions">
                        {question.answers.map((answer, i) =>
                            button(answer, () => props.onAnswer(answer), i === advised ? " question__btn--advised" : "", i))}
                        {button(t("waiting_reply"), props.onReply)}
                    </div>
                </>}
            </div>
        </HoldBelow>
    );
}

// An answer in the list can take its row away under the pointer: the second click of a double click then lands on the
// chat below, which must not select a word. Holds until the next press that is a click of its own.
function guardSecondClick() {
    const guard = (e: MouseEvent) => {
        if (e.detail > 1) e.preventDefault();
        else document.removeEventListener("mousedown", guard, true);
    };
    document.addEventListener("mousedown", guard, true);
}

// The line over a chat and, opened, the list of its open questions in its place. Nothing waits: nothing shows.
export function WaitingQuestions(props: { count: number; isOpen: boolean; loading?: boolean; toggle: () => void; close: () => void; children: React.ReactNode }) {
    const covers = props.isOpen && props.count > 0;
    // The page's raised bars are outside the chat: the body's class puts them under the backdrop (s.questions.css).
    React.useLayoutEffect(() => {
        if (!covers) return;
        document.body.classList.add("waiting_list_open");
        return () => document.body.classList.remove("waiting_list_open");
    }, [covers]);
    if (!props.count) return null;
    return (<>
        {/* A press outside the open list only folds it */}
        <DismissBackdrop className="waiting__backdrop" open={props.isOpen} onDismiss={props.close} tapOnly />
        <div className={`waiting${props.isOpen ? " waiting--open" : ""}`} data-testid="waiting">
            <Clickable onClick={props.toggle}>
                <button className="waiting__line" aria-expanded={props.isOpen}>
                    {props.loading
                        ? <span className="waiting__loading" role="status" aria-label={t("team_session_loading")} />
                        : <span className="question__dot" />}
                    <span className="waiting__count">{t("waiting_count").replace("{count}", String(props.count))}</span>
                    <span className="waiting__chevron" />
                </button>
            </Clickable>
            {props.isOpen && <div className="waiting__list" onMouseDown={guardSecondClick}>{props.children}</div>}
        </div>
    </>);
}
