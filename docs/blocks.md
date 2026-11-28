# Block Kit catalog

The blocks that work in messages posted with this server, with a minimal template, where each one is accepted and the limits Slack enforces. Generated from `slack_block_catalog`, so an agent can read the same data: call it with no argument for everything, or with a `block_type` for one block.

Pass blocks to `slack_send_message` (or any tool with a `blocks` parameter). The message text stays as the notification fallback. `slack_validate_blocks` asks Slack to check a payload without posting it and returns errors as JSON pointers plus a Block Kit Builder preview link.

## Higher-level tools

Most of the time you do not write these blocks by hand.

| Tool | Builds |
| --- | --- |
| `slack_post_chart` | 1 or 2 native `data_visualization` blocks (pie, bar, line, area) from plain series data. |
| `slack_post_table` | A sortable, paged `data_table` (default) or a plain `table`. |
| `slack_post_dashboard` | One message from parts: header, summary, KPI tiles, up to 2 charts, a table, cards in a carousel, a plan or task cards, collapsible sections, link buttons, footer. |
| `slack_post_report` | A root message with KPI tiles, charts and a table, plus one threaded reply per section. Everything is validated before the first post. |
| `slack_post_image` | An uploaded local image in an `image` block. |

## Charts, tables and layout at a glance

- Charts: `data_visualization` with four types only (pie, bar, line, area). No colors, orientation or stacking. Titles up to 50 characters, labels and series names up to 20, up to 12 series and 20 points, at most 2 charts per message. A chart goes directly in the message or alone and wide in a `layout` row; Slack rejects it inside a `container`. For anything else, use `slack_post_plot`.
- Tables: `table` is the plain block. `data_table` is sortable and paged, and numeric columns sort as numbers.
- Cards and carousels: `card` blocks go in a `carousel` (1 to 10 cards) or stand alone.
- Plans: a `plan` holds 1 to 50 tasks with a status of `in_progress`, `complete` or `error`. A single `task_card` stands alone. Slack rejects a plan and task cards in the same message.
- `layout` places blocks in rows (1 to 5, up to 3 items each) with at most one wide block per row. `container` is a collapsible group of up to 10 child blocks of limited types.

The details and the exact limits are below.

## `header`

Works in: messages, modals, home.

Limits:

- text: plain_text, max 150 chars
- level: 1-4 (optional)

Template:

```json
{
  "type": "header",
  "text": {
    "type": "plain_text",
    "text": "Weekly status"
  },
  "level": 1
}
```

## `section`

Works in: messages, modals, home.

Limits:

- text: 1-3000 chars (optional when fields is given)
- fields: max 10, 2 columns, 2000 chars each
- accessory: button, image, overflow, select menus, date/time pickers, checkboxes, radio buttons

Use a button with url as accessory so no interactivity handler is needed. Dates: put {{date:UNIX[:style]}} in any mrkdwn text (styles short, date, long, time, ago, iso) or the raw token <!date^UNIX^{date_short_pretty} {time}|fallback>; Slack renders it in the reader's timezone.

Template:

```json
{
  "type": "section",
  "text": {
    "type": "mrkdwn",
    "text": "*NT-101* refund flow retest\nDue 30/11"
  },
  "fields": [
    {
      "type": "mrkdwn",
      "text": "*Owner*\nAlex"
    },
    {
      "type": "mrkdwn",
      "text": "*State*\nproposed"
    }
  ],
  "accessory": {
    "type": "button",
    "text": {
      "type": "plain_text",
      "text": "Open ticket"
    },
    "url": "https://example.com/tickets/nt-101/",
    "action_id": "open_ticket"
  }
}
```

Variant `date_token`:

```json
{
  "type": "section",
  "text": {
    "type": "mrkdwn",
    "text": "Report ready <!date^1795801446^{date_short_pretty} {time}|2026-11-27 17:44 UTC>, <!date^1795801446^{ago}|2026-11-27 17:44 UTC>"
  }
}
```

## `divider`

Works in: messages, modals, home.

Limits:

- no fields

Template:

```json
{
  "type": "divider"
}
```

## `context`

Works in: messages, modals, home.

Limits:

- elements: max 10 image elements or text objects

Template:

```json
{
  "type": "context",
  "elements": [
    {
      "type": "mrkdwn",
      "text": "Source: ops tracker"
    },
    {
      "type": "mrkdwn",
      "text": "Updated *27/11*"
    }
  ]
}
```

## `context_actions`

Works in: messages.

Limits:

- elements: max 5 feedback_buttons or icon_button (icon: trash only)

Feedback buttons need an app that handles the click; they render but do nothing otherwise.

Template:

```json
{
  "type": "context_actions",
  "elements": [
    {
      "type": "feedback_buttons",
      "action_id": "feedback",
      "positive_button": {
        "text": {
          "type": "plain_text",
          "text": "Good"
        },
        "value": "good"
      },
      "negative_button": {
        "text": {
          "type": "plain_text",
          "text": "Bad"
        },
        "value": "bad"
      }
    }
  ]
}
```

## `actions`

Works in: messages, modals, home.

Limits:

- elements: max 25
- button text max 75 chars
- style: primary or danger

Buttons with url open the link in the browser, so no interactivity handler is needed.

Template:

```json
{
  "type": "actions",
  "elements": [
    {
      "type": "button",
      "text": {
        "type": "plain_text",
        "text": "Open ticket"
      },
      "url": "https://example.com/tickets/nt-101/",
      "action_id": "open_ticket"
    },
    {
      "type": "button",
      "text": {
        "type": "plain_text",
        "text": "Open board"
      },
      "url": "https://example.com/",
      "action_id": "open_board",
      "style": "primary"
    }
  ]
}
```

## `image`

Works in: messages, modals, home.

Limits:

- alt_text required, max 2000 chars
- image_url public, max 3000 chars
- png, jpg, jpeg, gif
- title: plain_text, max 2000 chars

For a local file use slack_post_image, or upload and pass slack_file {id} instead of image_url.

Template:

```json
{
  "type": "image",
  "image_url": "https://a.slack-edge.com/80588/img/plugins/app/bot_48.png",
  "alt_text": "App icon",
  "title": {
    "type": "plain_text",
    "text": "App icon"
  }
}
```

## `video`

Works in: messages, modals, home.

Limits:

- title and description max 200 chars
- author_name max 50 chars
- alt_text, title, thumbnail_url, video_url required

Slack accepted it from a user token in testing. Slack documents links.embed:write and an unfurl-domain match for apps, so another token may reject it.

Template:

```json
{
  "type": "video",
  "alt_text": "Intro video",
  "title": {
    "type": "plain_text",
    "text": "Intro video"
  },
  "title_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "video_url": "https://www.youtube.com/embed/dQw4w9WgXcQ",
  "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
}
```

## `rich_text`

Works in: messages, modals, home.

Limits:

- elements: rich_text_section, rich_text_list (style bullet|ordered), rich_text_quote, rich_text_preformatted
- inline: text (styles bold, italic, strike, code), link, user, channel, usergroup, emoji, date, broadcast, color

The date element shows a timestamp in the reader's timezone: {type: date, timestamp, format with {date_short_pretty} {time} tokens, fallback}.

Template:

```json
{
  "type": "rich_text",
  "elements": [
    {
      "type": "rich_text_section",
      "elements": [
        {
          "type": "text",
          "text": "Hello ",
          "style": {
            "bold": true
          }
        },
        {
          "type": "user",
          "user_id": "U012AB3CD"
        },
        {
          "type": "text",
          "text": " see "
        },
        {
          "type": "link",
          "url": "https://example.com/",
          "text": "example.com"
        }
      ]
    },
    {
      "type": "rich_text_list",
      "style": "bullet",
      "elements": [
        {
          "type": "rich_text_section",
          "elements": [
            {
              "type": "text",
              "text": "first item"
            }
          ]
        },
        {
          "type": "rich_text_section",
          "elements": [
            {
              "type": "text",
              "text": "second item",
              "style": {
                "italic": true
              }
            }
          ]
        }
      ]
    },
    {
      "type": "rich_text_quote",
      "elements": [
        {
          "type": "text",
          "text": "a quoted line"
        }
      ]
    },
    {
      "type": "rich_text_preformatted",
      "elements": [
        {
          "type": "text",
          "text": "print('code block')"
        }
      ]
    }
  ]
}
```

Variant `date_element`:

```json
{
  "type": "rich_text",
  "elements": [
    {
      "type": "rich_text_section",
      "elements": [
        {
          "type": "text",
          "text": "Updated "
        },
        {
          "type": "date",
          "timestamp": 1795801446,
          "format": "{date_short_pretty} {time}",
          "fallback": "2026-11-27 17:44 UTC"
        }
      ]
    }
  ]
}
```

## `markdown`

Works in: messages.

Limits:

- text: standard markdown, 12,000 chars across all markdown blocks in a message
- block_id is ignored
- not allowed inside layout

Slack converts it to header and rich_text blocks when the message is read back.

Template:

```json
{
  "type": "markdown",
  "text": "## Plan\n- **bold** and _italic_\n- [link](https://example.com/)\n\n> quote\n\n```\ncode\n```"
}
```

## `table`

Works in: messages, modals, home.

Limits:

- max 100 rows and 20 columns
- 10,000 characters across all cells
- cells: raw_text, raw_number, rich_text

slack_post_table with style simple builds this. First row is the header.

Template:

```json
{
  "type": "table",
  "rows": [
    [
      {
        "type": "raw_text",
        "text": "Ticket"
      },
      {
        "type": "raw_text",
        "text": "State"
      },
      {
        "type": "raw_text",
        "text": "Days late"
      }
    ],
    [
      {
        "type": "rich_text",
        "elements": [
          {
            "type": "rich_text_section",
            "elements": [
              {
                "type": "link",
                "url": "https://example.com/tickets/nt-101/",
                "text": "NT-101"
              }
            ]
          }
        ]
      },
      {
        "type": "raw_text",
        "text": "proposed"
      },
      {
        "type": "raw_number",
        "value": 21,
        "text": "21"
      }
    ],
    [
      {
        "type": "raw_text",
        "text": "NT-102"
      },
      {
        "type": "raw_text",
        "text": "proposed"
      },
      {
        "type": "raw_number",
        "value": 36,
        "text": "36"
      }
    ]
  ],
  "column_settings": [
    {
      "align": "left"
    },
    {
      "align": "left"
    },
    {
      "align": "right"
    }
  ]
}
```

## `data_table`

Works in: messages, home.

Limits:

- caption required
- page_size 1-100 (default 5)
- 2-201 rows (header + 200), 1-20 columns
- 20,000 characters across all cells
- header cells cannot be rich_text
- raw_text needs at least 1 char
- cells: raw_text, raw_number, rich_text, action_cell (button)

Sortable and paged; a column of only raw_number sorts numerically. slack_post_table builds this.

Template:

```json
{
  "type": "data_table",
  "caption": "Late tickets",
  "rows": [
    [
      {
        "type": "raw_text",
        "text": "Ticket"
      },
      {
        "type": "raw_text",
        "text": "State"
      },
      {
        "type": "raw_text",
        "text": "Days late"
      }
    ],
    [
      {
        "type": "rich_text",
        "elements": [
          {
            "type": "rich_text_section",
            "elements": [
              {
                "type": "link",
                "url": "https://example.com/tickets/nt-101/",
                "text": "NT-101"
              }
            ]
          }
        ]
      },
      {
        "type": "raw_text",
        "text": "proposed"
      },
      {
        "type": "raw_number",
        "value": 21,
        "text": "21"
      }
    ],
    [
      {
        "type": "raw_text",
        "text": "NT-102"
      },
      {
        "type": "raw_text",
        "text": "proposed"
      },
      {
        "type": "raw_number",
        "value": 36,
        "text": "36"
      }
    ]
  ],
  "page_size": 5
}
```

## `data_visualization`

Works in: messages, home, layout (alone in its row, wide).

Limits:

- title max 50 chars
- only pie, bar, line, area: no color, orientation or stacking fields
- 1-12 series (or pie segments), 1-20 points, labels and series names max 20 chars, series names unique
- every series needs one value per category; negative values are fine (not for pie)
- multi-series bar is grouped
- max 2 per message
- rejected inside container
- fine in a thread reply and inside a legacy attachment with color

slack_post_chart builds these from simple input.

Template:

```json
{
  "type": "data_visualization",
  "title": "Tickets by bar",
  "chart": {
    "type": "bar",
    "series": [
      {
        "name": "Open",
        "data": [
          {
            "label": "Mon",
            "value": 4
          },
          {
            "label": "Tue",
            "value": 6
          },
          {
            "label": "Wed",
            "value": 3
          }
        ]
      },
      {
        "name": "Done",
        "data": [
          {
            "label": "Mon",
            "value": 1
          },
          {
            "label": "Tue",
            "value": 2
          },
          {
            "label": "Wed",
            "value": 5
          }
        ]
      }
    ],
    "axis_config": {
      "categories": [
        "Mon",
        "Tue",
        "Wed"
      ],
      "x_label": "Day",
      "y_label": "Tickets"
    }
  }
}
```

Variant `pie`:

```json
{
  "type": "data_visualization",
  "title": "Tickets by pie",
  "chart": {
    "type": "pie",
    "segments": [
      {
        "label": "proposed",
        "value": 6
      },
      {
        "label": "parked",
        "value": 1
      },
      {
        "label": "held",
        "value": 1
      }
    ]
  }
}
```

Variant `line`:

```json
{
  "type": "data_visualization",
  "title": "Tickets by line",
  "chart": {
    "type": "line",
    "series": [
      {
        "name": "Open",
        "data": [
          {
            "label": "Mon",
            "value": 4
          },
          {
            "label": "Tue",
            "value": 6
          },
          {
            "label": "Wed",
            "value": 3
          }
        ]
      },
      {
        "name": "Done",
        "data": [
          {
            "label": "Mon",
            "value": 1
          },
          {
            "label": "Tue",
            "value": 2
          },
          {
            "label": "Wed",
            "value": 5
          }
        ]
      }
    ],
    "axis_config": {
      "categories": [
        "Mon",
        "Tue",
        "Wed"
      ],
      "x_label": "Day",
      "y_label": "Tickets"
    }
  }
}
```

Variant `area`:

```json
{
  "type": "data_visualization",
  "title": "Tickets by area",
  "chart": {
    "type": "area",
    "series": [
      {
        "name": "Open",
        "data": [
          {
            "label": "Mon",
            "value": 4
          },
          {
            "label": "Tue",
            "value": 6
          },
          {
            "label": "Wed",
            "value": 3
          }
        ]
      },
      {
        "name": "Done",
        "data": [
          {
            "label": "Mon",
            "value": 1
          },
          {
            "label": "Tue",
            "value": 2
          },
          {
            "label": "Wed",
            "value": 5
          }
        ]
      }
    ],
    "axis_config": {
      "categories": [
        "Mon",
        "Tue",
        "Wed"
      ],
      "x_label": "Day",
      "y_label": "Tickets"
    }
  }
}
```

## `layout`

Works in: messages, modals, home.

Limits:

- label required, max 150 chars
- rows 1-5, items 1-3 per row
- grid_lines: none, rows, outer
- item width: narrow, standard, wide
- at most one wide block (data_visualization, data_table, carousel) per row
- no markdown blocks inside
- layout > container > layout is too deep

Add fallback (context, divider, header, image, rich_text, section, table, video) for clients without layout support.

Template:

```json
{
  "type": "layout",
  "label": "Overview",
  "grid_lines": "outer",
  "rows": [
    {
      "items": [
        {
          "block": {
            "type": "section",
            "text": {
              "type": "mrkdwn",
              "text": "*9*\nopen tickets"
            }
          }
        },
        {
          "block": {
            "type": "section",
            "text": {
              "type": "mrkdwn",
              "text": "*5*\noverdue"
            }
          }
        },
        {
          "block": {
            "type": "section",
            "text": {
              "type": "mrkdwn",
              "text": "*6*\nSLA unacked"
            }
          }
        }
      ]
    }
  ],
  "fallback": [
    {
      "type": "section",
      "text": {
        "type": "mrkdwn",
        "text": "9 open | 5 overdue | 6 SLA unacked"
      }
    }
  ]
}
```

## `container`

Works in: messages, modals, home.

Limits:

- title plain_text max 150 chars (or rich_text_title)
- child_blocks max 10
- children: actions, context, divider, file, header, image, input, layout, rich_text, section, table, video
- data_visualization, data_table, carousel, card, plan are rejected inside

Template:

```json
{
  "type": "container",
  "title": {
    "type": "plain_text",
    "text": "Team: 3 tickets late"
  },
  "is_collapsible": true,
  "default_collapsed": true,
  "child_blocks": [
    {
      "type": "table",
      "rows": [
        [
          {
            "type": "raw_text",
            "text": "Ticket"
          },
          {
            "type": "raw_text",
            "text": "State"
          },
          {
            "type": "raw_text",
            "text": "Days late"
          }
        ],
        [
          {
            "type": "rich_text",
            "elements": [
              {
                "type": "rich_text_section",
                "elements": [
                  {
                    "type": "link",
                    "url": "https://example.com/tickets/nt-101/",
                    "text": "NT-101"
                  }
                ]
              }
            ]
          },
          {
            "type": "raw_text",
            "text": "proposed"
          },
          {
            "type": "raw_number",
            "value": 21,
            "text": "21"
          }
        ],
        [
          {
            "type": "raw_text",
            "text": "NT-102"
          },
          {
            "type": "raw_text",
            "text": "proposed"
          },
          {
            "type": "raw_number",
            "value": 36,
            "text": "36"
          }
        ]
      ]
    }
  ]
}
```

## `card`

Works in: messages, carousel.

Limits:

- title and subtitle max 150 chars
- body and subtext max 200 chars
- actions: max 3 buttons
- needs at least one of hero_image, title, actions, body

Title, body and subtext are text objects (mrkdwn or plain_text).

Template:

```json
{
  "type": "card",
  "title": {
    "type": "mrkdwn",
    "text": "*Maya*"
  },
  "body": {
    "type": "mrkdwn",
    "text": "Check template v3 before the 14:00 call"
  },
  "subtext": {
    "type": "mrkdwn",
    "text": "Direct message"
  },
  "actions": [
    {
      "type": "button",
      "text": {
        "type": "plain_text",
        "text": "Open Slack"
      },
      "url": "https://example.slack.com/",
      "action_id": "card_0"
    }
  ]
}
```

## `carousel`

Works in: messages.

Limits:

- elements: 1-10 cards

Cannot share a layout row with data_table or data_visualization.

Template:

```json
{
  "type": "carousel",
  "elements": [
    {
      "type": "card",
      "title": {
        "type": "mrkdwn",
        "text": "*Maya*"
      },
      "body": {
        "type": "mrkdwn",
        "text": "Check v3"
      },
      "actions": [
        {
          "type": "button",
          "text": {
            "type": "plain_text",
            "text": "Open"
          },
          "url": "https://example.slack.com/",
          "action_id": "card_0"
        }
      ]
    },
    {
      "type": "card",
      "title": {
        "type": "mrkdwn",
        "text": "*Ravi*"
      },
      "body": {
        "type": "mrkdwn",
        "text": "Reply on the supplier quote"
      }
    }
  ]
}
```

## `plan`

Works in: messages.

Limits:

- title required
- tasks 1-50, unique task_id
- status: in_progress, complete, error
- details and output are single rich_text objects, sources are url elements

Template:

```json
{
  "type": "plan",
  "title": "Today",
  "tasks": [
    {
      "task_id": "t1",
      "title": "Call Maya",
      "status": "complete"
    },
    {
      "task_id": "t2",
      "title": "Retest NT-101",
      "status": "in_progress",
      "details": {
        "type": "rich_text",
        "elements": [
          {
            "type": "rich_text_section",
            "elements": [
              {
                "type": "text",
                "text": "Due 30/11"
              }
            ]
          }
        ]
      },
      "sources": [
        {
          "type": "url",
          "url": "https://example.com/tickets/nt-101/",
          "text": "Open"
        }
      ]
    },
    {
      "task_id": "t3",
      "title": "Fix payment alert",
      "status": "error"
    }
  ]
}
```

## `task_card`

Works in: messages.

Limits:

- task_id, title, status required
- status: in_progress, complete, error
- hide_title hides the title

A single task outside a plan. Slack rejects a plan block and task_card blocks in the same message.

Template:

```json
{
  "type": "task_card",
  "task_id": "c1",
  "title": "Retest NT-101",
  "status": "in_progress",
  "details": {
    "type": "rich_text",
    "elements": [
      {
        "type": "rich_text_section",
        "elements": [
          {
            "type": "text",
            "text": "Due 30/11"
          }
        ]
      }
    ]
  }
}
```

## `file`

Works in: messages (read only).

Limits:

- external_id and source required; source is always remote

Cannot be posted directly: it only shows up when reading messages that carry a remote file (files.remote.add). Use slack_upload_file to share files.

Template:

```json
{
  "type": "file",
  "external_id": "ABCD1",
  "source": "remote"
}
```

## `alert`

Works in: modals only (not messages).

Limits:

- text max 500 chars
- level: default, info, warning, error, success

Slack rejects alert blocks in messages; shown for completeness.

Template:

```json
{
  "type": "alert",
  "level": "warning",
  "text": {
    "type": "mrkdwn",
    "text": "Heads up: this is a modal alert"
  }
}
```
