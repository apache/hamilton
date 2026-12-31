/*
 * Licensed to the Apache Software Foundation (ASF) under one
 * or more contributor license agreements.  See the NOTICE file
 * distributed with this work for additional information
 * regarding copyright ownership.  The ASF licenses this file
 * to you under the Apache License, Version 2.0 (the
 * "License"); you may not use this file except in compliance
 * with the License.  You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing,
 * software distributed under the License is distributed on an
 * "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
 * KIND, either express or implied.  See the License for the
 * specific language governing permissions and limitations
 * under the License.
 */

import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Histogram, Quantiles } from "./DAGWorksDescribe";

type ChartProps = {
  options: {
    plugins: {
      tooltip: {
        callbacks: {
          title: (context: { dataIndex: number }[]) => string;
        };
      };
    };
  };
};

const charts: ChartProps[] = [];

// jsdom has no canvas, so record the chart options instead of drawing.
vi.mock("react-chartjs-2", () => ({
  Bar: (props: ChartProps) => {
    charts.push(props);
    return null;
  },
}));

afterEach(() => {
  cleanup();
  charts.length = 0;
});

const getTooltip = (dataIndex: number) =>
  charts[0].options.plugins.tooltip.callbacks.title([{ dataIndex }]);

describe("Quantiles tooltip", () => {
  // The chart has one bar per percentile, so index 11 is the first bar above p10.
  it("shows the hovered bar for numeric columns", () => {
    render(
      <Quantiles
        quantiles={[{ "0.1": 1, "0.25": 2 }]}
        runIds={[1]}
        index={undefined}
        datatype="number"
      />
    );

    expect(getTooltip(0)).toBe("10%: 1");
    expect(getTooltip(10)).toBe("10%: 1");
    expect(getTooltip(11)).toBe("25%: 2");
  });

  it("shows the hovered bar for datetime columns", () => {
    render(
      <Quantiles
        quantiles={[
          {
            "0.1": new Date("2024-01-01T00:00:00Z"),
            "0.25": new Date("2024-01-02T00:00:00Z"),
          },
        ]}
        runIds={[1]}
        index={undefined}
        datatype="datetime"
      />
    );

    expect(getTooltip(0)).toBe("10%: 2024-01-01T00:00:00");
    expect(getTooltip(10)).toBe("10%: 2024-01-01T00:00:00");
    expect(getTooltip(11)).toBe("25%: 2024-01-02T00:00:00");
  });
});

describe("Histogram tooltip", () => {
  it("shows the hovered bin with both of its ends", () => {
    render(
      <Histogram
        histograms={[
          {
            "(2024-01-01 00:00:00+00:00, 2024-01-02 00:00:00+00:00]": 3,
            "(2024-01-02 00:00:00+00:00, 2024-01-03 00:00:00+00:00]": 4,
          },
        ]}
        runIds={[1]}
        datatype="datetime"
      />
    );

    expect(getTooltip(0)).toBe("(2024-01-01,2024-01-02]: 3");
    expect(getTooltip(1)).toBe("(2024-01-02,2024-01-03]: 4");
  });
});
