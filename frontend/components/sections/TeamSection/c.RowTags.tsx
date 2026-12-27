import React from "react";

// A task's tags on its board row: one line of whole tags, the ones that don't fit are wrapped out of sight
// (CSS only, nothing is measured). --first-tag bounds how far a short first tag's room is kept.
export function RowTags(props: { taskId: string; tags: string[] }) {
    return (
        <span className="team_section__row_tags" style={{ "--first-tag": props.tags[0].length } as React.CSSProperties}
              title={props.tags.join(", ")} data-testid={`task-tags-${props.taskId}`}>
            {props.tags.map(tag => <span key={tag} className="team_section__tag team_section__tag--muted team_section__tag--label">{tag}</span>)}
        </span>
    );
}
