import { useEffect, useRef, useState } from "react";

import type { Behavior, DayCount, Outcome } from "./api";
import { OUTCOMES } from "./labels";
import { day, number, TableBox } from "./ui";

// Thứ tự màu cố định theo thực thể, đã kiểm tra khả năng phân biệt cho người mù màu.
const SERIES: Outcome[] = ["succeeded", "denied", "failed", "unknown"];

function scale(max: number): { top: number; ticks: number[] } {
  if (max <= 4) return { top: Math.max(max, 1), ticks: [0, Math.max(max, 1)] };
  const raw = max / 3;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= raw) ?? raw;
  const count = Math.ceil(max / step);
  return { top: step * count, ticks: Array.from({ length: count + 1 }, (_, i) => i * step) };
}

/** Cột có đầu trên bo tròn, chân nằm trên trục. */
function bar(x: number, y: number, width: number, height: number, round: boolean): string {
  const r = round ? Math.min(4, width / 2, height) : 0;
  return `M${x} ${y + height}V${y + r}Q${x} ${y} ${x + r} ${y}H${x + width - r}Q${x + width} ${y} ${x + width} ${y + r}V${y + height}Z`;
}

const W = 760;
const H = 220;
const LEFT = 44;
const BOTTOM = 26;
const TOP = 10;
const PLOT = H - BOTTOM - TOP;

function Axis({ top, ticks }: { top: number; ticks: number[] }) {
  return (
    <g className="axis">
      {ticks.map((tick) => {
        const y = TOP + PLOT - (tick / top) * PLOT;
        return (
          <g key={tick}>
            <line x1={LEFT} x2={W} y1={y} y2={y} className={tick === 0 ? "base" : ""} />
            <text x={LEFT - 8} y={y + 4} textAnchor="end">
              {number(tick)}
            </text>
          </g>
        );
      })}
    </g>
  );
}

function Legend({ items }: { items: { label: string; slot: number }[] }) {
  return (
    <ul className="legend">
      {items.map((item) => (
        <li key={item.label}>
          <span className={`swatch s${item.slot}`} aria-hidden /> {item.label}
        </li>
      ))}
    </ul>
  );
}

function Toggle({ table, set }: { table: boolean; set: (value: boolean) => void }) {
  return (
    <button type="button" className="quiet" aria-pressed={table} onClick={() => set(!table)}>
      {table ? "Xem biểu đồ" : "Xem bảng số liệu"}
    </button>
  );
}

export function EventHistory({ days }: { days: DayCount[] }) {
  const [active, setActive] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const total = (row: DayCount) => SERIES.reduce((sum, name) => sum + row[name], 0);
  const used = SERIES.filter((name) => days.some((row) => row[name] > 0));
  const { top, ticks } = scale(Math.max(...days.map(total)));
  const step = (W - LEFT) / days.length;
  const width = Math.min(24, step - 2);
  const shown = active === null ? null : days[active];
  const plot = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Màn hình hẹp phải cuộn ngang: bắt đầu ở ngày mới nhất.
    if (plot.current) plot.current.scrollLeft = plot.current.scrollWidth;
  }, [table]);
  return (
    <figure className="chart">
      <div className="chart-head">
        <Legend items={used.map((name) => ({ label: OUTCOMES[name], slot: SERIES.indexOf(name) + 1 }))} />
        <Toggle table={table} set={setTable} />
      </div>
      {table ? (
        <TableBox label="Số sự kiện theo ngày">
          <thead>
            <tr>
              <th>Ngày (UTC)</th>
              {used.map((name) => (
                <th key={name} className="num">
                  {OUTCOMES[name]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {days.map((row) => (
              <tr key={row.day}>
                <td>{day(row.day)}</td>
                {used.map((name) => (
                  <td key={name} className="num">
                    {number(row[name])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </TableBox>
      ) : (
        <div className="plot" ref={plot}>
          <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Số sự kiện mỗi ngày theo kết quả">
            <Axis top={top} ticks={ticks} />
            {days.map((row, index) => {
              const x = LEFT + index * step + (step - width) / 2;
              const parts = used.filter((name) => row[name] > 0);
              const bases = parts.map((_, i) =>
                parts.slice(0, i).reduce((sum, name) => sum + (row[name] / top) * PLOT, 0),
              );
              return (
                <g
                  key={row.day}
                  tabIndex={0}
                  role="img"
                  aria-label={`${day(row.day)}: ${parts.map((n) => `${OUTCOMES[n]} ${row[n]}`).join(", ") || "không có sự kiện"}`}
                  className={active === index ? "mark active" : "mark"}
                  onPointerEnter={() => setActive(index)}
                  onPointerLeave={() => setActive(null)}
                  onFocus={() => setActive(index)}
                  onBlur={() => setActive(null)}
                >
                  <rect x={LEFT + index * step} y={TOP} width={step} height={PLOT} className="hit" />
                  {parts.map((name, i) => {
                    const full = (row[name] / top) * PLOT;
                    const height = Math.max(full - (i ? 2 : 0), 1); // khe 2px giữa các đoạn
                    const y = TOP + PLOT - (bases[i] ?? 0) - full;
                    return (
                      <path
                        key={name}
                        className={`s${SERIES.indexOf(name) + 1}`}
                        d={bar(x, y, width, height, i === parts.length - 1)}
                      />
                    );
                  })}
                </g>
              );
            })}
            <g className="axis">
              {days.map((row, index) =>
                index % Math.ceil(days.length / 6) === 0 ? (
                  <text key={row.day} x={LEFT + index * step + step / 2} y={H - 8} textAnchor="middle">
                    {day(row.day)}
                  </text>
                ) : null,
              )}
            </g>
          </svg>
          {shown && active !== null && (
            <div
              className="tooltip"
              style={{ left: `${((LEFT + (active + 0.5) * step) / W) * 100}%` }}
              data-side={active > days.length / 2 ? "left" : "right"}
            >
              <strong>{day(shown.day)}</strong>
              {used.map((name) => (
                <span key={name}>
                  <i className={`swatch s${SERIES.indexOf(name) + 1}`} /> {OUTCOMES[name]}
                  <b>{number(shown[name])}</b>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </figure>
  );
}

const PAIR = [
  { label: "Trung vị trong baseline", slot: 1 },
  { label: "Giờ cao nhất hiện tại", slot: 2 },
];

/** So số yêu cầu mỗi giờ: trung vị đã học và mức cao nhất gần đây, cùng một trục. */
export function HourChart({ row, learned }: { row: Behavior["hours"][number]; learned: boolean }) {
  const [active, setActive] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const baseline = row.baseline_median;
  const { top, ticks } = scale(Math.max(1, ...row.current_max, ...baseline.map((v) => v ?? 0)));
  const step = (W - LEFT) / 24;
  const width = Math.min(11, (step - 6) / 2);
  const text = (value: number | null | undefined) => (value == null ? "không có mẫu" : number(value));
  return (
    <figure className="chart">
      <div className="chart-head">
        <Legend items={learned ? PAIR : PAIR.slice(1)} />
        <Toggle table={table} set={setTable} />
      </div>
      {table ? (
        <TableBox label={`Số yêu cầu ${row.api} theo giờ`}>
          <thead>
            <tr>
              <th>Giờ UTC</th>
              <th className="num">{PAIR[0]?.label}</th>
              <th className="num">{PAIR[1]?.label}</th>
            </tr>
          </thead>
          <tbody>
            {row.current_max.map((value, hour) => (
              <tr key={hour}>
                <td>{hour}:00</td>
                <td className="num">{text(baseline[hour])}</td>
                <td className="num">{number(value)}</td>
              </tr>
            ))}
          </tbody>
        </TableBox>
      ) : (
        <div className="plot">
          <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label={`Số yêu cầu ${row.api} theo giờ UTC`}>
            <Axis top={top} ticks={ticks} />
            {row.current_max.map((value, hour) => {
              const middle = LEFT + (hour + 0.5) * step;
              const pair = [baseline[hour] ?? 0, value];
              return (
                <g
                  key={hour}
                  tabIndex={0}
                  role="img"
                  aria-label={`${hour} giờ: baseline ${text(baseline[hour])}, hiện tại ${value}`}
                  className={active === hour ? "mark active" : "mark"}
                  onPointerEnter={() => setActive(hour)}
                  onPointerLeave={() => setActive(null)}
                  onFocus={() => setActive(hour)}
                  onBlur={() => setActive(null)}
                >
                  <rect x={LEFT + hour * step} y={TOP} width={step} height={PLOT} className="hit" />
                  {pair.map((amount, i) =>
                    amount > 0 ? (
                      <path
                        key={i}
                        className={`s${i + 1}`}
                        d={bar(
                          i ? middle + 1 : middle - width - 1,
                          TOP + PLOT - (amount / top) * PLOT,
                          width,
                          (amount / top) * PLOT,
                          true,
                        )}
                      />
                    ) : null,
                  )}
                </g>
              );
            })}
            <g className="axis">
              {[0, 6, 12, 18, 23].map((hour) => (
                <text key={hour} x={LEFT + (hour + 0.5) * step} y={H - 8} textAnchor="middle">
                  {hour}:00
                </text>
              ))}
            </g>
          </svg>
          {active !== null && (
            <div
              className="tooltip"
              style={{ left: `${((LEFT + (active + 0.5) * step) / W) * 100}%` }}
              data-side={active > 12 ? "left" : "right"}
            >
              <strong>{active}:00 UTC</strong>
              {learned && (
                <span>
                  <i className="swatch s1" /> Baseline <b>{text(baseline[active])}</b>
                </span>
              )}
              <span>
                <i className="swatch s2" /> Hiện tại <b>{number(row.current_max[active] ?? 0)}</b>
              </span>
            </div>
          )}
        </div>
      )}
    </figure>
  );
}
