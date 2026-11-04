import { KeyboardEvent, ReactNode, useEffect, useRef, useState } from 'react';

interface Props<T> {
  items: T[];
  rowHeight: number;
  render: (item: T, index: number) => ReactNode;
  getKey: (item: T) => string | number;
  selectedIndex?: number;
  onSelectIndex?: (index: number) => void;
  label: string;
  onNearEnd?: () => void;
}

/** Fixed-row-height windowing: only visible rows are mounted, so thousands of flows stay responsive. */
export function VirtualList<T>({ items, rowHeight, render, getKey, selectedIndex = -1, onSelectIndex, label, onNearEnd }: Props<T>) {
  const ref = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(600);

  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    const observer = new ResizeObserver(() => setHeight(element.clientHeight));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const element = ref.current;
    if (!element || selectedIndex < 0) return;
    const top = selectedIndex * rowHeight;
    if (top < element.scrollTop) element.scrollTop = top;
    else if (top + rowHeight > element.scrollTop + element.clientHeight) element.scrollTop = top + rowHeight - element.clientHeight;
  }, [rowHeight, selectedIndex]);

  const overscan = 8;
  const start = Math.max(0, Math.floor(scrollTop / rowHeight) - overscan);
  const end = Math.min(items.length, Math.ceil((scrollTop + height) / rowHeight) + overscan);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!onSelectIndex || items.length === 0) return;
    if (event.key === 'ArrowDown') { event.preventDefault(); onSelectIndex(Math.min(items.length - 1, selectedIndex + 1)); }
    if (event.key === 'ArrowUp') { event.preventDefault(); onSelectIndex(Math.max(0, selectedIndex - 1)); }
    if (event.key === 'Home') { event.preventDefault(); onSelectIndex(0); }
    if (event.key === 'End') { event.preventDefault(); onSelectIndex(items.length - 1); }
  };

  return (
    <div
      ref={ref}
      className="virtual-list"
      role="listbox"
      aria-label={label}
      tabIndex={0}
      aria-activedescendant={selectedIndex >= 0 && items[selectedIndex] ? `row-${getKey(items[selectedIndex])}` : undefined}
      onKeyDown={onKeyDown}
      onScroll={(event) => {
        const target = event.currentTarget;
        setScrollTop(target.scrollTop);
        if (onNearEnd && target.scrollTop + target.clientHeight > target.scrollHeight - rowHeight * 10) onNearEnd();
      }}
    >
      <div style={{ height: items.length * rowHeight, position: 'relative' }}>
        {items.slice(start, end).map((item, offset) => {
          const index = start + offset;
          return (
            <div
              key={getKey(item)}
              id={`row-${getKey(item)}`}
              role="option"
              aria-selected={index === selectedIndex}
              className={`virtual-row ${index === selectedIndex ? 'selected' : ''}`}
              style={{ position: 'absolute', top: index * rowHeight, height: rowHeight, left: 0, right: 0 }}
              onClick={() => onSelectIndex?.(index)}
            >
              {render(item, index)}
            </div>
          );
        })}
      </div>
    </div>
  );
}
