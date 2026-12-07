import { Heatmap } from "@mantine/charts";
import {
  Grid,
  Container,
  Title,
  Switch,
  Group,
  Table,
  ScrollArea,
  Box,
  SemiCircleProgress,
} from "@mantine/core";
import { data } from "./data";
import { useEffect, useState } from "react";

const getItemCounts = (data: { Date: string; Item: string }[]) => {
  const dateMap: Record<string, number> = {};

  data.forEach((item) => {
    const date = new Date(`${item.Date}, 2025 UTC`);
    const newDate = date.toISOString().split("T")[0];
    dateMap[newDate] = (dateMap[newDate] || 0) + 1;
  });

  return dateMap;
};

const tooltipLabel = ({
  date,
  value,
}: {
  date: string;
  value: number | null;
}) => {
  if (!value) {
    return `${date}: 0 items`;
  } else if (value === 1) {
    return `${date}: 1 item`;
  }
  return `${date}: ${value} items`;
};

export default function Streak() {
  document.title = "Baking Calendar";

  // set document title to an icon from a URL
  const link = document.createElement("link");
  link.rel = "icon";
  link.type = "image/png";
  link.href = "https://img.icons8.com/pulsar-color/96/bakery.png";
  document.head.appendChild(link);

  const [activeDate, setActiveDate] = useState<Date | null>(null);
  const [weekendsAndVacationVisible, setWeekendsAndVacationVisible] =
    useState(false);
  const heatmapData = getItemCounts(data);

  useEffect(() => {
    const weekElements = document.querySelectorAll('[data-id="week"]');

    weekElements.forEach((weekElement) => {
      const children = Array.from(weekElement.children) as HTMLElement[];
      // make the last two children visible or invisible
      if (children.length > 1) {
        children[children.length - 1].style.visibility =
          weekendsAndVacationVisible ? "visible" : "hidden";
        children[children.length - 2].style.visibility =
          weekendsAndVacationVisible ? "visible" : "hidden";
      }
    });

    // iterate through weeks as array, if index 7, 8, or 9 make the week hidden
    const weekArray = Array.from(weekElements);
    weekArray.forEach((weekElement, index) => {
      if (index === 7 || index === 8 || index === 9) {
        (weekElement as HTMLElement).style.visibility =
          weekendsAndVacationVisible ? "visible" : "hidden";
      }
    });

    // if date is between march 1 and march 19 inclusive then mark hidden
    const heatmapElements = document.querySelectorAll(".mantine-Heatmap-rect");
    heatmapElements.forEach((heatmapElement) => {
      const date = heatmapElement.getAttribute("data-date");
      if (date) {
        const month = new Date(date).getMonth();
        const day = new Date(date).getDate();
        if (month === 2 && day >= 1 && day <= 19) {
          (heatmapElement as HTMLElement).style.visibility =
            weekendsAndVacationVisible ? "visible" : "hidden";
        }
      }
    });

    // Mark national holidays hidden
    heatmapElements.forEach((heatmapElement) => {
      const date = heatmapElement.getAttribute("data-date");
      if (
        [
          "2025-01-20",
          "2025-02-17",
          "2025-04-18",
          "2025-05-26",
          "2025-06-19",
          "2025-07-04",
          "2025-07-18",
          "2025-08-03",
          "2025-08-25",
          "2025-08-26",
          "2025-08-27",
          "2025-08-28",
          "2025-08-29",
          "2025-09-05",
          "2025-09-08",
          "2025-11-20",
          "2025-11-21",
        ].includes(date ?? "")
      ) {
        (heatmapElement as HTMLElement).style.visibility =
          weekendsAndVacationVisible ? "visible" : "hidden";
      }
    });
  }, [weekendsAndVacationVisible]);

  const getRows = (date: Date | null) => {
    if (!date) return null;
    let filteredData = data;
    if (date) {
      filteredData = data.filter((element) => {
        const elementDate = new Date(`${element.Date}, 2025 UTC`);
        return elementDate.toDateString() === date.toDateString();
      });
    }

    return filteredData.map((element) => (
      <Table.Tr key={element.Date + element.Item} data-date={element.Date}>
        <Table.Td>
          {new Date(`${element.Date}, 2025`).toLocaleDateString("en-us", {
            year: "numeric",
            month: "long",
            day: "numeric",
          })}
        </Table.Td>
        <Table.Td>{element.Item}</Table.Td>
      </Table.Tr>
    ));
  };

  return (
    <Container size="xl">
      <header>
        <Title order={1}>{document.title}</Title>
      </header>
      <Grid style={{ marginTop: "10vh" }}>
        <Grid.Col span={12}>
          <Group justify="center">
            <SemiCircleProgress
              fillDirection="left-to-right"
              orientation="up"
              filledSegmentColor="orange"
              size={200}
              thickness={6}
              value={data.length}
              label={data.length}
              labelPosition="center"
              style={{ fontSize: "24px" }}
            />
          </Group>
        </Grid.Col>
        <Grid.Col span={12} style={{ marginTop: "10vh" }}>
          <Group justify="flex-end">
            <Switch
              checked={weekendsAndVacationVisible}
              onChange={(event) =>
                setWeekendsAndVacationVisible(event.currentTarget.checked)
              }
              label="Show Weekends and Vacation"
            />
          </Group>
        </Grid.Col>
        <Grid.Col span={12} style={{ width: "100%" }}>
          <ScrollArea w={"80vw"} h={"100%"} type="auto" scrollbars="x">
            <Box style={{ width: "max-content" }}>
              <Heatmap
                data={heatmapData}
                startDate={"2025-01-13"}
                endDate={new Date().toISOString().split("T")[0]}
                getTooltipLabel={tooltipLabel}
                withMonthLabels={true}
                firstDayOfWeek={0}
                gap={10}
                rectRadius={20}
                rectSize={25}
                fontSize={15}
                getRectProps={({ date }) => ({
                  onClick: () => setActiveDate(new Date(date + "T00:00:00Z")),
                  "data-date": date,
                })}
                style={{
                  width: "100%",
                  root: {
                    width: "100%",
                    padding: 0,
                  },
                }}
                colors={[
                  "var(--mantine-color-orange-3)",
                  "var(--mantine-color-orange-6)",
                  "var(--mantine-color-orange-9)",
                ]}
              />
            </Box>
          </ScrollArea>
        </Grid.Col>
        <Grid.Col
          span={12}
          style={{
            position: "relative",
          }}
        >
          <Box mb={40}>
            <Table
              stickyHeader
              style={{
                position: "absolute",
                top: "0%",
              }}
            >
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Date</Table.Th>
                  <Table.Th>Item</Table.Th>
                  <Table.Th>Recipe</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>{getRows(activeDate)}</Table.Tbody>
            </Table>
          </Box>
          <Box mt={225} style={{ width: "100%", height: "300px" }}>
            <iframe 
              src="https://embed.ente.io/?t=hJJUcLgLP4#5DTP8584QqR9DX7mG1XtDAvp22Sho4TnGbbN5U8SvT7m" 
              width="100%" 
              height="100%" 
              style={{ border: 'none' }} 
              allowFullScreen
            />
        </Box>
        </Grid.Col>
      </Grid>
    </Container>
  );
}
