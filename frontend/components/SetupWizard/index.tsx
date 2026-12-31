import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { useAction } from "@/components/toolkit/InputProvider";
import { LoadingOverlay } from "@/components/LoadingOverlay";
import { DialogFrame } from "@/components/TeamSettings/c.DialogFrame";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { TeamStep } from "./c.TeamStep";
import { MembersStep } from "./c.MembersStep";
import { AgentStep } from "./c.AgentStep";
import { ModelStep } from "./c.ModelStep";
import { SetupWizardStore, finishSetup, setupWizardStore } from "./store";
import "./s.setup_wizard.css";

// Setup of a new project's team, a dialog over the project.
export const SetupWizard = observer(function SetupWizard() {
    const id = shownProjectId();
    if (!id) return null;
    return <Wizard key={id} store={setupWizardStore(id)} teamId={appStore.agent.session.project!.team!.team_id} />;
});

// The project the wizard is shown over, if it is.
function shownProjectId(): string | null {
    const id = appStore.state.setupWizardProjectId;
    if (!id || id !== appStore.project.selectedProjectId || appStore.project.isSelectingProject) return null;
    // Teams exist in managed projects only, and not on agents older than teams.
    const session = appStore.agent.session;
    return session.teams && session.project?.team ? id : null;
}

const Wizard = observer(function Wizard(props: { store: SetupWizardStore; teamId: string | null }) {
    const { store, teamId } = props;
    // The project has a team: set up just now, or it had one before.
    const members = appStore.agent.session.project!.team!.members.length;
    React.useEffect(() => {
        // Ours closes once the agent has answered and its members are here, so the Lead's chat can show at once.
        if (!teamId || (store.starting && !(store.started && members))) return;
        if (teamId === store.madeTeamId || teamId === store.ownTeamId) finishSetup(store.projectId);
        else appStore.state.closeSetupWizard();
    }, [teamId, store.starting, store.started, members]);

    // As Skip setup: the choices stay for "Set up team". Not while the team is being made.
    const close = () => { if (!store.starting) appStore.state.closeSetupWizard(); };
    useAction('dialog', 'close', close, []);

    // While starting nothing behind the preloader takes the keys: the rest of the page is inert, the dialog's box
    // has the focus. A layout effect: the page is usable again before the closing dialog gives the focus back.
    React.useLayoutEffect(() => {
        const box = document.querySelector<HTMLElement>(".setup_wizard");
        if (!store.starting || !box) return;
        const behind = Array.from(document.body.children).filter(e => !e.contains(box) && !e.hasAttribute("inert"));
        behind.forEach(e => e.setAttribute("inert", ""));
        box.focus({ preventScroll: true });
        return () => behind.forEach(e => e.removeAttribute("inert"));
    }, [store.starting]);

    const own = store.choice === "own";
    // An own team has its members and models already.
    const steps = [
        { id: "agent", title: t("wizard_step_agent"), off: false },
        { id: "team", title: t("wizard_step_team"), off: false },
        { id: "members", title: t("wizard_step_members"), off: own },
        { id: "model", title: t("wizard_step_model"), off: own },
    ];
    // Its label stays while starting: the preloader over the content says what happens.
    const mainLabel = store.failure ? t("wizard_try_again")
        : store.isLastStep ? t("wizard_start") : t("wizard_next");

    const stepTabs = (
        <div className="setup_wizard__steps">
            {steps.map(s => (
                <span key={s.id} className={`setup_wizard__step${s.id === store.step ? " setup_wizard__step--current" : ""}${s.off ? " setup_wizard__step--off" : ""}`}>{s.title}</span>
            ))}
        </div>
    );
    const skip = (
        <Clickable onClick={close}>
            <button className="setup_wizard__text_btn" data-testid="wizard-skip" disabled={store.starting} title={store.starting ? t("wizard_starting") : undefined}>{t("wizard_skip")}</button>
        </Clickable>
    );
    // "Try again" waits for the connection.
    const offline = !!store.failure && !appStore.agent.isConnected;
    const bar = (
        <div className="setup_wizard__bar">
            <Clickable onClick={() => { if (!store.starting) store.back(); }}>
                <button className={`activity_bar__dialog_btn activity_bar__dialog_btn--cancel${store.step === "agent" ? " setup_wizard__hidden" : ""}`}
                        data-testid="wizard-back" disabled={store.starting} title={store.starting ? t("wizard_starting") : undefined}>{t("wizard_back")}</button>
            </Clickable>
            <span className="teams_settings__hint setup_wizard__reason" data-testid="wizard-reason">{store.blocked}</span>
            <Clickable onClick={() => store.next()}>
                <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" data-testid="wizard-next" data-dialog-button="main"
                        disabled={store.starting || offline || !!store.blocked} title={store.blocked ?? (offline ? store.failure! : undefined)}>{mainLabel}</button>
            </Clickable>
        </div>
    );

    return (
        <DialogFrame title={stepTabs} right={skip} actions={bar} onClose={close} component="dialog" narrow className="setup_wizard" fieldEnter testId="setup-wizard">
            <div className="setup_wizard__body">
                {/* Keyed: every step starts scrolled to its top. */}
                <div key={store.step} className="setup_wizard__page" {...(store.starting ? { inert: "" } as object : {})}>
                    <div className="setup_wizard__content">
                        {store.step === "agent" ? <AgentStep store={store} /> : store.step === "team" ? <TeamStep store={store} /> : store.step === "members" ? <MembersStep store={store} /> : <ModelStep store={store} />}
                        {store.failure && (
                            <div ref={el => el?.scrollIntoView({ block: "nearest" })} className="teams_settings__error setup_wizard__failure" data-testid="wizard-failure">
                                {t("wizard_not_started").replace("{reason}", store.failure)}
                            </div>
                        )}
                    </div>
                </div>
                {store.starting && <LoadingOverlay text={t("wizard_starting_team")} />}
            </div>
        </DialogFrame>
    );
});
