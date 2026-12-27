import { isBrTag } from "@/utils/markdown";

type MdNode = { type: string; value?: string; children?: MdNode[] };

// Texts written by older versions of the editor hold `<br />` for an empty line or an empty table cell.
// A tag that is all of its block is left out, so it is not shown as text; a tag inside a sentence or in code stays.
function strip(node: MdNode) {
    if (!node.children) return;
    const alone = node.children.length === 1;
    const inline = node.type === "paragraph" || node.type === "tableCell";
    node.children = node.children.filter(c => !(c.type === "html" && (alone || !inline) && isBrTag(c.value ?? "")));
    node.children.forEach(strip);
}

export function remarkEmptyLineTags() {
    return strip;
}
