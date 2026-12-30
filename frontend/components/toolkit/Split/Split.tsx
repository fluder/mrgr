import React, { useEffect, useMemo, useCallback, useRef, useState } from 'react';
import Pane from './pane';
import Sash from './sash';
import SashContent from './SashContent';
import {
    classNames,
    bodyDisableUserSelect,
    paneClassName,
    splitClassName,
    splitDragClassName,
    splitVerticalClassName,
    splitHorizontalClassName,
    sashDisabledClassName,
    sashHorizontalClassName,
    sashVerticalClassName,
    assertsSize
} from './base';
import { PULL_OPEN_PX } from '@/utils/panes';
import { IAxis, ISplitProps, IPaneConfigs, ICacheSizes } from './types';

const renderSash = (active: boolean) => <SashContent active={active} type='vscode' />;

const Split = ({
    children,
    sizes: propSizes,
    allowResize = true,
    split = 'vertical',
    className: wrapClassName,
    resizerSize = 4,
    performanceMode = false,
    onChange = () => null,
    onDragStart = () => null,
    onDragEnd = () => null,
    onNoRoom,
    ...others
}: ISplitProps) => {
    const axis = useRef<IAxis>({ x: 0, y: 0 });
    const wrapper = useRef<HTMLDivElement>(null);
    const cacheSizes = useRef<ICacheSizes>({ sizes: [], sashPosSizes: [] });
    const prevWrapSize = useRef<number>(0);
    // Only the size on the split axis is kept, so a resize of the other axis (or a move)
    // does not re-render the Split.
    const [wrapSize, setWrapSize] = useState<number>(0);
    const [isDragging, setDragging] = useState<boolean>(false);

    const {
        sizeName,
        splitPos,
        splitAxis
    } = useMemo(() => ({
        sizeName: split === 'vertical' ? 'width' as const : 'height' as const,
        splitPos: split === 'vertical' ? 'left' as const : 'top' as const,
        splitAxis: split === 'vertical' ? 'x' as const : 'y' as const
    }), [split]);

    useEffect(() => {
        const resizeObserver = new ResizeObserver(() => {
            const rect = wrapper.current?.getBoundingClientRect();
            setWrapSize(rect ? rect[sizeName] : 0);
        });
        resizeObserver.observe(wrapper.current!);
        return () => {
            resizeObserver.disconnect();
        };
    }, [sizeName]);

    // Get limit sizes via children
    const paneLimitSizes = useMemo(() => children.map(childNode => {
        const limits = [0, Infinity];
        if (childNode.type === Pane) {
            const { minSize, maxSize } = childNode.props as IPaneConfigs;
            limits[0] = assertsSize(minSize, wrapSize, 0);
            limits[1] = assertsSize(maxSize, wrapSize);
        }
        return limits;
    }), [children, wrapSize]);

    const paneConfig = (i: number): IPaneConfigs => children[i].type === Pane ? children[i].props as IPaneConfigs : {};
    const dragMin = (i: number) => paneConfig(i).dragMinSize ?? paneLimitSizes[i][0];
    // Closed by its owner: the size given is 0, so no minimum applies.
    const isClosed = (i: number) => !!paneConfig(i).collapsible && assertsSize(propSizes[i], wrapSize) === 0;

    const fitted = useMemo(function () {
        let count = 0;
        let curSum = 0;
        const res = children.map((child, index) => {
            let size = assertsSize(propSizes[index], wrapSize);
            // Clamp against minSize: if the resolved size is smaller than the declared
            // minimum, use the minimum (in absolute pixels) instead of the default.
            // Skip when wrapSize is 0 (container not yet measured) to avoid bogus overflow.
            if (size !== Infinity && wrapSize > 0 && child.type === Pane) {
                const { minSize } = child.props as IPaneConfigs;
                if (minSize !== undefined && !isClosed(index)) {
                    const minPx = assertsSize(minSize, wrapSize, 0);
                    if (size < minPx) size = minPx;
                }
            }
            size === Infinity ? count++ : curSum += size;
            return size;
        });

        const hasPinned = children.some(child => child.type === Pane && !!(child.props as IPaneConfigs).pinned);
        const prevSize = prevWrapSize.current;
        const isContainerResize = prevSize > 0 && prevSize !== wrapSize;

        // Rescaling below is for display only: onChange fires only on a user drag (onDragging).
        // Saved sizes are shared by every open client of the account; writing back a rescale for
        // this container's width made two clients of different widths overwrite each other forever.

        // resize or illegal size input, recalculate pane sizes
        // also trigger when container resized with pinned panes and percentage-based sizes (curSum === wrapSize)
        // Skip entirely when wrapSize is 0 (container not yet measured).
        if (wrapSize > 0 && (curSum > wrapSize || (!count && curSum < wrapSize) || (hasPinned && isContainerResize))) {
            if (hasPinned) {
                // Convert propSizes at the previous container size to get the true pixel value of pinned panes
                const baseRes = children.map((_, index) =>
                    assertsSize(propSizes[index], prevSize || wrapSize)
                );
                const pinnedMask = children.map(child =>
                    child.type === Pane && !!(child.props as IPaneConfigs).pinned
                );
                const pinnedSum = baseRes.reduce((acc, size, i) =>
                    pinnedMask[i] && size !== Infinity ? acc + size : acc, 0
                );
                const nonPinnedCurSum = baseRes.reduce((acc, size, i) =>
                    !pinnedMask[i] && size !== Infinity ? acc + size : acc, 0
                );
                const nonPinnedAvail = wrapSize - pinnedSum;
                // 'auto' panes take what the sized ones leave.
                const autoCount = baseRes.filter((size, i) => !pinnedMask[i] && size === Infinity).length;
                const result = baseRes.map((size, i) => {
                    if (pinnedMask[i]) return size;
                    if (size === Infinity) return (nonPinnedAvail - nonPinnedCurSum) / autoCount;
                    if (autoCount) return size;
                    return nonPinnedCurSum > 0 ? size * nonPinnedAvail / nonPinnedCurSum : nonPinnedAvail;
                });
                return result;
            }

            const cacheNum = (curSum - wrapSize) / curSum;
            const result = res.map(size => {
                return size === Infinity ? 0 : size - size * cacheNum;
            });
            // Scaling down must not undo a minimum: the largest other pane gives the difference.
            // When the minimums do not all fit, the later pane keeps its own.
            result.forEach((size, i) => {
                const missing = (isClosed(i) ? 0 : paneLimitSizes[i][0]) - size;
                if (missing <= 0) return;
                result[i] += missing;
                const others = result.map((other, j) => j === i ? -Infinity : other);
                result[others.indexOf(Math.max(...others))] -= missing;
            });
            return result;
        }

        if (count > 0) {
            const average = (wrapSize - curSum) / count;
            return res.map(size => {
                return size === Infinity ? average : size;
            });
        }

        return res;
    }, [...propSizes, ...paneLimitSizes.map(limits => limits[0]), children.length, wrapSize]);

    // A pinned collapsible pane takes what the other pane's minimum leaves, and closes under its own
    // minimum. This is for display only, so it comes back when the container grows.
    const sizes = useMemo(() => {
        const i = children.findIndex((_, index) => paneConfig(index).collapsible && paneConfig(index).pinned);
        if (i < 0 || children.length !== 2 || wrapSize <= 0) return fitted;
        const j = 1 - i;
        const wanted = assertsSize(propSizes[i], prevWrapSize.current || wrapSize);
        let size = Math.min(wanted === Infinity ? fitted[i] : wanted, wrapSize - paneLimitSizes[j][0]);
        if (isClosed(i) || size < paneLimitSizes[i][0]) size = 0;
        const result = [...fitted];
        result[i] = size;
        result[j] = wrapSize - size;
        return result;
    }, [fitted]);

    // The last open width of each pane: the content of a closed one keeps it.
    const openSizes = useRef<number[]>([]);
    sizes.forEach((size, i) => { if (size > 0 && wrapSize > 0) openSizes.current[i] = size; });

    useEffect(() => {
        prevWrapSize.current = wrapSize;
    }, [wrapSize]);

    const sashPosSizes = useMemo(() => (
        sizes.reduce((a, b) => [...a, a[a.length - 1] + b], [0])
    ), [sizes]);

    const dragStart = useCallback(function (e) {
        document?.body?.classList?.add(bodyDisableUserSelect);
        axis.current = { x: e.pageX, y: e.pageY };
        cacheSizes.current = { sizes, sashPosSizes };
        setDragging(true);
        onDragStart(e);
    }, [onDragStart, sizes, sashPosSizes]);

    const dragEnd = useCallback(function (e) {
        document?.body?.classList?.remove(bodyDisableUserSelect);
        axis.current = { x: e.pageX, y: e.pageY };
        cacheSizes.current = { sizes, sashPosSizes };
        setDragging(false);
        onDragEnd(e);
    }, [onDragEnd, sizes, sashPosSizes]);

    const onDragging = useCallback(function (e, i) {
        const curAxis: IAxis = { x: e.pageX, y: e.pageY };
        let distanceX = curAxis[splitAxis] - axis.current[splitAxis];

        // The distance is measured from the drag start, so it is applied to the sizes of the drag start
        // (the sizes of the current render already include the previous moves).
        const startSizes = cacheSizes.current.sizes as number[];
        const c = [i, i + 1].find(index => paneConfig(index).collapsible);
        if (c !== undefined) {
            const o = c === i ? i + 1 : i;
            const [min, max] = paneLimitSizes[c];
            const start = startSizes[c];
            const pulled = start + (c === i ? distanceX : -distanceX);
            const room = start + startSizes[o] - dragMin(o);
            let size = 0;
            if (pulled >= (start === 0 ? PULL_OPEN_PX : min)) {
                size = Math.min(Math.max(pulled, min), Math.max(min, room), max);
            }
            // A press on the grip of a closed pane changes nothing.
            if (size === 0 && sizes[c] === 0) return;
            if (size > 0 && start === 0 && room < min) onNoRoom?.();
            const next = [...startSizes];
            next[c] = size;
            next[o] = startSizes[c] + startSizes[o] - size;
            onChange(next);
            return;
        }

        // Never positive / negative: a pane already under its minimum is not moved by the limit.
        const leftBorder = Math.min(0, -Math.min(
            startSizes[i] - dragMin(i),
            paneLimitSizes[i + 1][1] - startSizes[i + 1]
        ));
        const rightBorder = Math.max(0, Math.min(
            startSizes[i + 1] - dragMin(i + 1),
            paneLimitSizes[i][1] - startSizes[i]
        ));

        if (distanceX < leftBorder) {
            distanceX = leftBorder;
        }
        if (distanceX > rightBorder) {
            distanceX = rightBorder;
        }

        const nextSizes = [...startSizes];
        nextSizes[i] += distanceX;
        nextSizes[i + 1] -= distanceX;

        onChange(nextSizes);
    }, [paneLimitSizes, onChange, onNoRoom, sizes]);

    // The sashes get handlers that never change, so a memoised Sash is not re-rendered by each Split
    // render; they call the handlers of the latest render.
    const latestHandlers = useRef({ dragStart, dragEnd, onDragging });
    latestHandlers.current = { dragStart, dragEnd, onDragging };
    const sashHandlers = useMemo(() => ({
        onDragStart: (e: any) => latestHandlers.current.dragStart(e),
        onDragging: (e: any, i: number) => latestHandlers.current.onDragging(e, i),
        onDragEnd: (e: any) => latestHandlers.current.dragEnd(e)
    }), []);

    const paneFollow = !(performanceMode && isDragging);
    const paneSizes = paneFollow ? sizes : cacheSizes.current.sizes;
    const panePoses = paneFollow ? sashPosSizes:  cacheSizes.current.sashPosSizes;

    return (
        <div
            className={classNames(
                splitClassName,
                split === 'vertical' && splitVerticalClassName,
                split === 'horizontal' && splitHorizontalClassName,
                isDragging && splitDragClassName,
                wrapClassName
            )}
            ref={wrapper}
            {...others}
        >
            {children.map((childNode, childIndex) => {
                const isPane = childNode.type === Pane;
                const paneProps = isPane ? childNode.props : {};

                const collapsible = !!paneProps.collapsible;
                const closed = collapsible && wrapSize > 0 && paneSizes[childIndex] === 0;
                const kept = openSizes.current[childIndex];
                const content = isPane ? paneProps.children : childNode;

                return (
                    <Pane
                        key={childIndex}
                        className={classNames(paneClassName, paneProps.className, closed && 'split__pane--closed')}
                        style={{
                            ...paneProps.style,
                            [sizeName]: paneSizes[childIndex],
                            [splitPos]: panePoses[childIndex]
                        }}
                    >
                        {collapsible ? (
                            <div className="split__keep" style={{ "--split-kept": kept ? `${kept}px` : "100%" } as React.CSSProperties}>
                                {content}
                            </div>
                        ) : content}
                    </Pane>
                );
            })}
            {sashPosSizes.slice(1, -1).map((posSize, index) => {
                // The divider of a closed pane is its grip, kept inside the container.
                const closedAt = [index, index + 1].find(i => paneConfig(i).collapsible && wrapSize > 0 && paneSizes[i] === 0);
                return (
                <Sash
                    key={index}
                    index={index}
                    className={classNames(
                        !allowResize && sashDisabledClassName,
                        split === 'vertical'
                            ? sashVerticalClassName
                            : sashHorizontalClassName,
                        closedAt !== undefined && (closedAt === index ? 'react-split__sash--closed-start' : 'react-split__sash--closed-end')
                    )}
                    style={closedAt !== undefined ? {} : {
                        [sizeName]: resizerSize,
                        [splitPos]: (posSize as number) - resizerSize / 2 - 6
                    }}
                    render={renderSash}
                    onDragStart={sashHandlers.onDragStart}
                    onDragging={sashHandlers.onDragging}
                    onDragEnd={sashHandlers.onDragEnd}
                />
                );
            })}
        </div>
    );
};

export default Split;
