"use client";

import { ChartColumn } from "lucide-react";
import { Bar, BarChart, LabelList, XAxis, YAxis } from "recharts";
import { EmptyState } from "@/components/dashboard/empty-state";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ChartContainer, ChartTooltip, ChartTooltipContent } from "@/components/ui/chart";

const CONFIG = { count: { label: "Bookings", color: "var(--chart-1)" } };

export type CountRow = { label: string; longLabel?: string; count: number };

/** Bookings per day as columns, or per source as horizontal bars. */
export function CountChart({
  title,
  description,
  rows,
  horizontal = false,
}: {
  title: string;
  description: string;
  rows: CountRow[];
  horizontal?: boolean;
}) {
  const isEmpty = rows.every((row) => row.count === 0);
  const categories = { dataKey: "label", tickLine: false, axisLine: false };
  const values = { type: "number", hide: true, domain: [0, "dataMax"] } as const;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent>
        {isEmpty ? (
          <EmptyState
            icon={ChartColumn}
            title="No bookings in the last 7 days"
            text="New bookings from voice, chat and staff will appear here."
          />
        ) : (
          <>
            <ChartContainer config={CONFIG} className="aspect-auto h-52 w-full" aria-hidden>
              <BarChart
                data={rows}
                layout={horizontal ? "vertical" : "horizontal"}
                margin={{ top: 20, right: horizontal ? 32 : 0, left: 0, bottom: 0 }}
                barCategoryGap="30%"
              >
                {horizontal ? (
                  <>
                    <XAxis {...values} />
                    <YAxis {...categories} type="category" width={72} />
                  </>
                ) : (
                  <>
                    <XAxis {...categories} interval={0} />
                    <YAxis {...values} />
                  </>
                )}
                <ChartTooltip
                  cursor={{ fill: "var(--muted)" }}
                  content={
                    <ChartTooltipContent
                      labelFormatter={(label, items) =>
                        items?.[0]?.payload?.longLabel ?? label
                      }
                    />
                  }
                />
                <Bar
                  dataKey="count"
                  fill="var(--color-count)"
                  radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]}
                  maxBarSize={28}
                  isAnimationActive={false}
                >
                  <LabelList
                    dataKey="count"
                    position={horizontal ? "right" : "top"}
                    className="fill-foreground"
                    fontSize={12}
                  />
                </Bar>
              </BarChart>
            </ChartContainer>
            {/* The same numbers for screen readers. */}
            <table className="sr-only">
              <caption>{title}</caption>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.label}>
                    <th scope="row">{row.longLabel ?? row.label}</th>
                    <td>{row.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </CardContent>
    </Card>
  );
}
