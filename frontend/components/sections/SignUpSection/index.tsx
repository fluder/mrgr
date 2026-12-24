import React from "react";
import { container } from "@/utils/mobx";
import { MIN_PASSWORD_LENGTH, SignUpSectionStore } from "./store";
import { TextInput } from "@/components/toolkit/TextInput";
import { t } from "@/i18n";
import "./s.sign_up_section.css";


export const SignUpSection = container((props: {
    store: SignUpSectionStore
}) => {
    const store = props.store;

    return (
        <div className="sign_up_section">
            <div className="sign_up_section__form">
                <TextInput
                    className="sign_up_section__input"
                    placeholder={t("sign_up_full_name")}
                    value={store.fullName}
                    onChange={(v) => store.setFullName(v)}
                    submitOnEnter
                    onEnter={() => store.submit()}
                    disabled={store.isLoading}
                />
                <div className="sign_up_section__field">
                    <TextInput
                        className="sign_up_section__input"
                        type="email"
                        placeholder={t("sign_up_email")}
                        value={store.email}
                        onChange={(v) => store.setEmail(v)}
                        submitOnEnter
                        onEnter={() => store.submit()}
                        disabled={store.isLoading}
                    />
                    <div className="sign_up_section__field_error">{store.emailRefused && t("sign_up_email_invalid")}</div>
                </div>
                <div className="sign_up_section__field">
                    <TextInput
                        className="sign_up_section__input"
                        password
                        placeholder={t("sign_up_password")}
                        value={store.password}
                        onChange={(v) => store.setPassword(v)}
                        submitOnEnter
                        onEnter={() => store.submit()}
                        disabled={store.isLoading}
                    />
                    <div className="sign_up_section__field_error">{store.passwordRefused && t("sign_up_password_short").replace("{min}", String(MIN_PASSWORD_LENGTH))}</div>
                </div>
                <button
                    className="sign_up_section__button"
                    onClick={() => store.submit()}
                    disabled={store.isLoading}
                >
                    {store.isLoading ? t("sign_up_submitting") : t("sign_up_submit")}
                </button>
                <div className="sign_up_section__error">{store.error}</div>
            </div>
        </div>
    );
}, SignUpSectionStore);
