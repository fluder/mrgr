import React from "react";
import ReactMarkdown, { uriTransformer } from "react-markdown";
import remarkGfm from "remark-gfm";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { unsavedGuard } from "@/components/toolkit/UnsavedGuard/store";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { codeLinkFor, openCodeLink } from "@/app_store/code_links";
import { AttachmentImage } from "@/components/AgentPane/attachments";
import { attachmentIdOf } from "@/components/AgentPane/attachments/store";
import { isExternalHref, NEW_TAB_ATTRS } from "@/utils/external_link";
import { rehypeImageRows } from "./images";
import { remarkEmptyLineTags } from "./empty_lines";
import "./s.markdown.css";

const LinkIcon = () => (
    <svg className="markdown__task_link_icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M7 17L17 7M8 7h9v9" /></svg>
);

// Inline code that is exactly the id of a task of the team (open or closed) is a link that opens the task.
// Otherwise inline code naming a project file (`path`, `path:line`, a unique path end) opens it in the editor;
// a name several files end with opens search with it.
const InlineCode = observer(function InlineCode(props: { inline?: boolean; className?: string; children?: React.ReactNode }) {
    const { inline, children, node, ...rest } = props as typeof props & { node?: unknown };
    const text = Array.isArray(children) && children.length === 1 ? children[0] : children;
    const id = inline && typeof text === "string" ? text : null;
    if (id && appStore.agent.team?.tasks.some(x => x.id === id)) {
        const open = () => {
            if (id === appStore.state.teamTaskId) appStore.state.showTeamTask(id);
            else unsavedGuard.guardLeave(() => appStore.state.showTeamTask(id));
        };
        return (
            <code
                {...rest}
                className="markdown__task_link"
                role="link"
                tabIndex={0}
                onClick={open}
                onKeyDown={e => { if (e.key === "Enter") open(); }}
            >{children}<LinkIcon /></code>
        );
    }
    const link = inline && typeof text === "string" ? codeLinkFor(text) : null;
    if (link) {
        const open = () => openCodeLink(link);
        return (
            <code
                {...rest}
                className="markdown__task_link"
                role="link"
                tabIndex={0}
                title={link.file ? link.file + (link.line ? ":" + link.line : "") : undefined}
                onClick={open}
                onKeyDown={e => { if (e.key === "Enter") open(); }}
            >{children}</code>
        );
    }
    return <code {...rest}>{children}</code>;
});

function safeDecode(s: string): string {
    try { return decodeURI(s); } catch { return s; }
}

// A Markdown link whose target names a project file opens the editor instead of navigating.
const Link = observer(function Link(props: React.AnchorHTMLAttributes<HTMLAnchorElement> & { node?: unknown }) {
    const { node, href, ...rest } = props;
    const link = href ? codeLinkFor(safeDecode(href)) : null;
    if (link) {
        return (
            <a
                {...rest}
                href={href}
                title={link.file ? link.file + (link.line ? ":" + link.line : "") : undefined}
                onClick={e => { e.preventDefault(); openCodeLink(link); }}
            />
        );
    }
    return <a {...rest} href={href} {...(isExternalHref(href) ? NEW_TAB_ATTRS : {})} />;
});

function nodeText(n: React.ReactNode): string {
    if (n == null || typeof n === "boolean") return "";
    if (typeof n === "string" || typeof n === "number") return String(n);
    if (Array.isArray(n)) return n.map(nodeText).join("");
    return nodeText((n as React.ReactElement<{ children?: React.ReactNode }>).props?.children);
}

// Code block with a copy-all button (the whole block text).
function CodeBlock(props: React.HTMLAttributes<HTMLPreElement> & { node?: unknown }) {
    const { node, ...rest } = props;
    return (
        <div className="markdown__code_block">
            <pre {...rest} />
            <CopyButton className="copy_button--corner copy_button--autohide" text={() => nodeText(props.children).replace(/\n$/, "")} />
        </div>
    );
}

const components = {
    pre: CodeBlock as any,
    code: InlineCode as any,
    a: Link as any,
    // `attachment:<id>` images of tasks and messages; other sources render as before.
    img: ((props: React.ImgHTMLAttributes<HTMLImageElement> & { node?: unknown }) => {
        const { node, ...rest } = props;
        const id = attachmentIdOf(props.src);
        return id ? <AttachmentImage id={id} alt={props.alt} /> : <img {...rest} />;
    }) as any,
    table: (props: React.TableHTMLAttributes<HTMLTableElement>) => (
        <div className="markdown__table_wrap"><table {...props} /></div>
    ),
};

// The address itself is the link, so a label (or an image's alt) can't hide where it goes; it stands before the link.
function AddressLink(props: { href?: string; label?: React.ReactNode }) {
    const { href = "", label } = props;
    if (!href || /^(#|javascript:|attachment:)/.test(href)) return <>{label}</>;
    const text = nodeText(label);
    const named = label && ![href, safeDecode(href), "mailto:" + text].includes(text);
    const link = <a href={href} {...NEW_TAB_ATTRS} referrerPolicy="no-referrer">{href}</a>;
    return named ? <>{label} ({link})</> : link;
}

const PlainHeading = (props: { children?: React.ReactNode }) => <p>{props.children}</p>;

// For text from outside the team: no image is loaded and no line stands out as a heading.
const untrustedComponents = {
    ...components,
    a: ((props: { href?: string; children?: React.ReactNode }) => <AddressLink href={props.href} label={props.children} />) as any,
    img: ((props: { src?: string; alt?: string }) => <AddressLink href={props.src} label={props.alt} />) as any,
    h1: PlainHeading, h2: PlainHeading, h3: PlainHeading, h4: PlainHeading, h5: PlainHeading, h6: PlainHeading,
};

// Memoised on its props: the text is parsed again only when the text (or class) changes, not on every re-render of the parent.
export const Markdown = React.memo(function Markdown(props: { text: string; className?: string; untrusted?: boolean }) {
    return (
        <div className={"markdown" + (props.className ? " " + props.className : "")}>
            <ReactMarkdown remarkPlugins={[remarkGfm, remarkEmptyLineTags]} rehypePlugins={props.untrusted ? [] : [rehypeImageRows]}
                           components={props.untrusted ? untrustedComponents : components}
                           transformImageUri={(src: string) => attachmentIdOf(src) ? src : uriTransformer(src)}>{props.text}</ReactMarkdown>
        </div>
    );
});
