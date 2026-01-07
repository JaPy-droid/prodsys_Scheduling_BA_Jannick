from __future__ import annotations

import json
import os
from typing import List, Optional

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import plotly.express as px

from prodsys.models.performance_data import Event
from prodsys.models.production_system_data import ProductionSystemData


def _events_to_machine_assignment_figure(
        events: List[Event],
        production_system: Optional[ProductionSystemData] = None,
        scheduling_order: Optional[SchedulingOrder] = None,
        title: Optional[str] = None,
):
    """
    Build a machine-assignment chart:
    - Y-axis: Resource (machine)
    - X-axis: Time
    - Rectangles: Operations/Processes (jobs) on each resource.
    """
    if not events:
        raise ValueError("No events provided for machine assignment chart.")

    job_of_product = {}
    if production_system and hasattr(production_system, "job_data"):
        for job in production_system.job_data:
            for pid in job.product_ids:
                job_of_product[pid] = job.ID

    # Map product_instance_id -> order_id when scheduling_order is available
    product_instance_to_order = {}
    if scheduling_order is not None:
        for _, (prod_id, order_id, _processes,
                product_instance_id) in scheduling_order.product_instances_index_map.items():
            product_instance_to_order[product_instance_id] = order_id

    rows = []
    for e in events:
        if e.time is None or e.resource is None:
            continue

        # Skip end state events
        if e.activity == "end state" or e.state_type == "Loading" or e.state_type == "Unloading":
            continue

        # Check if this is a setup event
        is_setup = (
                e.state == "Setup"
                or (hasattr(e, "state_type") and str(e.state_type) == "Setup")
                or (hasattr(e, "State_Type") and str(e.State_Type) == "Setup")
        )

        # Check if this is a transport event
        origin_location = getattr(e, "origin_location", None) or getattr(e, "Origin location", None)
        target_location = getattr(e, "target_location", None) or getattr(e, "Target location", None)
        is_transport = origin_location is not None or target_location is not None

        start = float(e.time)
        # Ensure finish is always greater than start
        finish = float(e.expected_end_time) if e.expected_end_time is not None else start + 1.0
        if finish <= start:
            finish = start + 1.0  # Ensure minimum width

        # Derive identifiers with robust fallbacks
        product = e.product or ""
        product_base = product.split("_")[0] if product else ""
        product_instance_id = getattr(e, "product_instance_id", None) or getattr(e, "product_instance", None) or product

        # Setup events should not be affiliated with any order
        if is_setup:
            order_id = "setup"
        else:
            order_id = (
                    getattr(e, "order_id", None)
                    or getattr(e, "order", None)
                    or product_instance_to_order.get(product_instance_id)
                    or job_of_product.get(product, None)
                    or job_of_product.get(product_base, None)
                    or "unknown_order"
            )

        operation = str(e.process or e.state or "")

        rows.append(
            {
                "Resource": str(e.resource),  # machine lane
                "Product": product,
                "ProductInstance": product_instance_id,
                "Order": order_id,
                "Operation": operation,
                "Start": start,
                "Finish": finish,
                "IsTransport": is_transport,
                "OriginLocation": str(origin_location) if origin_location else "",
                "TargetLocation": str(target_location) if target_location else "",
            }
        )

    if not rows:
        raise ValueError("No suitable events to plot in machine assignment chart.")

    df = pd.DataFrame(rows)

    # Calculate duration
    df["Duration"] = df["Finish"] - df["Start"]

    # Get unique resources and create y-positions
    unique_resources = sorted(df["Resource"].unique())

    # Colors per order_id (setup events get grey)
    unique_orders = df["Order"].unique()
    color_palette = px.colors.qualitative.Set3 + px.colors.qualitative.Pastel + px.colors.qualitative.Dark2
    colors = (color_palette * ((len(unique_orders) // len(color_palette)) + 1))[:len(unique_orders)]
    order_to_color = {}
    for i, order in enumerate(unique_orders):
        if order == "setup":
            order_to_color[order] = "grey"  # Setup events are grey
        else:
            order_to_color[order] = colors[i] if i < len(colors) else colors[i % len(colors)]

    # Create figure
    fig = go.Figure()

    # Add a bar (rectangle) for each order
    for order in unique_orders:
        order_df = df[df["Order"] == order]

        # Create transport info strings for hover
        transport_info = [
            f'Origin: {orig}<br>Destination: {dest}<br>'
            if is_transport and (orig or dest)
            else ''
            for orig, dest, is_transport in zip(
                order_df["OriginLocation"].tolist(),
                order_df["TargetLocation"].tolist(),
                order_df["IsTransport"].tolist()
            )
        ]

        fig.add_trace(go.Bar(
            name=order,
            x=order_df["Duration"].tolist(),
            y=order_df["Resource"].tolist(),
            base=order_df["Start"].tolist(),
            orientation='h',
            marker=dict(
                color=order_to_color[order],
                line=dict(color='black', width=1)
            ),
            text=(order_df["ProductInstance"] + " | " + order_df["Operation"]).tolist(),
            textposition='inside',
            hovertemplate='<b>Order: %{fullData.name}</b><br>' +
                          'Product instance: %{text}<br>' +
                          'Resource: %{y}<br>' +
                          'Start: %{base:.2f}<br>' +
                          'Finish: %{customdata[0]:.2f}<br>' +
                          'Duration: %{customdata[1]:.2f}<br>' +
                          '%{customdata[5]}' +  # Transport info (empty string if not transport)
                          '<extra></extra>',
            customdata=list(zip(
                order_df["Finish"].tolist(),
                order_df["Duration"].tolist(),
                order_df["Product"].tolist(),
                order_df["ProductInstance"].tolist(),
                order_df["IsTransport"].tolist(),
                transport_info,
            ))
        ))

    # Update layout
    max_finish = df["Finish"].max()
    chart_title = "Machine Assignment Chart"
    if title:
        chart_title = f"{chart_title} - {title}"
    fig.update_layout(
        title=chart_title,
        xaxis_title="Time",
        yaxis_title="Resource",
        xaxis=dict(range=[0, max_finish * 1.1]),
        yaxis=dict(
            categoryorder='array',
            categoryarray=list(reversed(unique_resources)),  # Reverse for top-down
        ),
        height=max(400, len(unique_resources) * 80),  # Dynamic height based on number of resources
        barmode='overlay',  # Allow bars to overlap if needed
        showlegend=True,
        legend=dict(title="Order"),
    )

    return fig


def _add_product_instances_overview(
        html_content: str,
        scheduling_order: Optional[SchedulingOrder] = None,
        events: Optional[List[Event]] = None,
) -> str:
    """
    Add a scrollable product instances overview table grouped by order.

    Args:
        html_content: The HTML content from Plotly
        scheduling_order: Optional SchedulingOrder to extract product instance information
        events: Optional list of events to show scheduled operations

    Returns:
        HTML content with product instances table added
    """
    if scheduling_order is None:
        return html_content

    # Extract scheduled operations from events if available
    scheduled_operations = {}
    if events:
        for e in events:
            if e.time is None or e.resource is None:
                continue
            # Skip end state events, loading, unloading
            if e.activity == "end state" or e.state_type == "Loading" or e.state_type == "Unloading":
                continue
            # Skip setup events
            is_setup = (
                    e.state == "Setup"
                    or (hasattr(e, "state_type") and str(e.state_type) == "Setup")
                    or (hasattr(e, "State_Type") and str(e.State_Type) == "Setup")
            )
            if is_setup:
                continue

            product_instance_id = getattr(e, "product_instance_id", None) or getattr(e, "product_instance",
                                                                                     None) or e.product or ""
            operation = str(e.process or e.state or "")
            resource = str(e.resource)
            start_time = float(e.time)
            end_time = float(e.expected_end_time) if e.expected_end_time is not None else start_time

            if product_instance_id not in scheduled_operations:
                scheduled_operations[product_instance_id] = []
            scheduled_operations[product_instance_id].append({
                "operation": operation,
                "resource": resource,
                "start": start_time,
                "end": end_time,
            })

    # Extract product instances grouped by order
    order_to_instances = {}
    for idx, (prod_id, order_id, process_list,
              product_instance_id) in scheduling_order.product_instances_index_map.items():
        if order_id not in order_to_instances:
            order_to_instances[order_id] = []

        # Get scheduled operations for this product instance
        scheduled_ops = scheduled_operations.get(product_instance_id, [])
        # Sort by start time
        scheduled_ops.sort(key=lambda x: x["start"])

        order_to_instances[order_id].append({
            "index": idx,
            "product_id": prod_id,
            "product_instance_id": product_instance_id,
            "process_count": len(process_list),
            "processes": process_list,
            "scheduled_operations": scheduled_ops,
        })

    # Generate HTML table
    table_rows = []
    for order_id in sorted(order_to_instances.keys()):
        instances = sorted(order_to_instances[order_id], key=lambda x: x["index"])

        # Order header
        table_rows.append(f'''
            <tr class="order-header">
                <td colspan="5"><strong>Order: {order_id}</strong> ({len(instances)} product instance(s))</td>
            </tr>
        ''')

        # Product instances in this order
        for inst in instances:
            processes_str = ", ".join(inst["processes"])

            # Format scheduled operations
            if inst["scheduled_operations"]:
                ops_info = []
                for op in inst["scheduled_operations"]:
                    ops_info.append(f"{op['operation']}@{op['resource']} ({op['start']:.1f}-{op['end']:.1f})")
                scheduled_str = "<br>".join(ops_info)
            else:
                scheduled_str = "<em>No operations scheduled</em>"

            table_rows.append(f'''
            <tr class="product-instance-row">
                <td>{inst["product_instance_id"]}</td>
                <td>{inst["product_id"]}</td>
                <td>{inst["process_count"]}</td>
                <td>{processes_str}</td>
                <td>{scheduled_str}</td>
            </tr>
            ''')

    table_html = f'''
    <div id="product-instances-overview" style="margin-top: 30px; padding: 20px; border-top: 2px solid #ddd;">
        <h3 style="margin-top: 0;">Product Instances Overview</h3>
        <div style="max-height: 400px; overflow-y: auto; border: 1px solid #ddd; border-radius: 4px;">
            <table style="width: 100%; border-collapse: collapse; font-size: 12px;">
                <thead style="position: sticky; top: 0; background-color: #f5f5f5; z-index: 10;">
                    <tr style="border-bottom: 2px solid #ddd;">
                        <th style="padding: 10px; text-align: left; border-bottom: 2px solid #ddd;">Product Instance ID</th>
                        <th style="padding: 10px; text-align: left; border-bottom: 2px solid #ddd;">Product ID</th>
                        <th style="padding: 10px; text-align: center; border-bottom: 2px solid #ddd;"># Processes</th>
                        <th style="padding: 10px; text-align: left; border-bottom: 2px solid #ddd;">Processes</th>
                        <th style="padding: 10px; text-align: left; border-bottom: 2px solid #ddd;">Scheduled Operations</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(table_rows)}
                </tbody>
            </table>
        </div>
    </div>
    <style>
        .order-header {{
            background-color: #e8f4f8;
            font-weight: bold;
        }}
        .order-header td {{
            padding: 12px 10px;
            border-bottom: 1px solid #ccc;
        }}
        .product-instance-row {{
            background-color: #ffffff;
        }}
        .product-instance-row:hover {{
            background-color: #f0f0f0;
        }}
        .product-instance-row td {{
            padding: 8px 10px;
            border-bottom: 1px solid #eee;
        }}
        #product-instances-overview {{
            font-family: Arial, sans-serif;
        }}
    </style>
    '''

    # Insert table before closing body tag
    if '</body>' in html_content:
        html_content = html_content.replace('</body>', table_html + '</body>')
    else:
        # If no body tag, append at the end
        html_content = html_content + table_html

    return html_content


def _add_hover_highlighting_script(html_content: str) -> str:
    """
    Add JavaScript to highlight all bars with the same product_instance_id on hover.

    Args:
        html_content: The HTML content from Plotly

    Returns:
        HTML content with custom JavaScript added
    """
    highlight_script = """
    <script>
    (function() {
        function initHighlighting() {
            var gd = document.querySelector('.plotly-graph-div');
            if (!gd || !gd.data) {
                setTimeout(initHighlighting, 100);
                return;
            }

            // Store original marker settings for each trace
            var originalMarkers = [];
            gd.data.forEach(function(trace, traceIndex) {
                originalMarkers[traceIndex] = {
                    color: trace.marker ? (Array.isArray(trace.marker.color) ? trace.marker.color.slice() : trace.marker.color) : null,
                    line: trace.marker && trace.marker.line ? JSON.parse(JSON.stringify(trace.marker.line)) : null
                };
            });

            // Function to highlight bars with same product_instance_id
            function highlightProductInstance(productInstanceId) {
                if (!productInstanceId) return;

                gd.data.forEach(function(trace, traceIndex) {
                    if (!trace.customdata || trace.customdata.length === 0) return;

                    var newColors = [];
                    var newLineWidths = [];
                    var highlightColor = 'rgba(255, 255, 0, 0.8)'; // Bright yellow highlight
                    var dimColor = 'rgba(200, 200, 200, 0.3)'; // Dimmed gray
                    var highlightLineWidth = 3;
                    var normalLineWidth = 1;

                    for (var i = 0; i < trace.customdata.length; i++) {
                        var custom = trace.customdata[i];
                        // custom[3] is product_instance_id
                        if (custom && custom.length > 3 && String(custom[3]) === String(productInstanceId)) {
                            newColors.push(highlightColor);
                            newLineWidths.push(highlightLineWidth);
                        } else {
                            // Dim other bars
                            var origColor = originalMarkers[traceIndex].color;
                            if (Array.isArray(origColor) && i < origColor.length) {
                                newColors.push(dimColor);
                            } else {
                                newColors.push(dimColor);
                            }
                            newLineWidths.push(normalLineWidth);
                        }
                    }

                    var update = {
                        'marker.color': [newColors],
                        'marker.line.width': [newLineWidths]
                    };

                    Plotly.restyle(gd, update, traceIndex);
                });
            }

            // Function to reset all colors
            function resetColors() {
                gd.data.forEach(function(trace, traceIndex) {
                    var orig = originalMarkers[traceIndex];
                    var update = {};
                    if (orig.color !== null) {
                        update['marker.color'] = [orig.color];
                    }
                    if (orig.line !== null) {
                        update['marker.line.width'] = [orig.line.width || 1];
                    }
                    if (Object.keys(update).length > 0) {
                        Plotly.restyle(gd, update, traceIndex);
                    }
                });
            }

            // Listen to hover events
            gd.on('plotly_hover', function(data) {
                if (data.points && data.points.length > 0) {
                    var point = data.points[0];
                    if (point.customdata && point.customdata.length > 3) {
                        var productInstanceId = point.customdata[3];
                        highlightProductInstance(productInstanceId);
                    }
                }
            });

            // Reset on unhover
            gd.on('plotly_unhover', function() {
                resetColors();
            });
        }

        // Initialize when DOM is ready
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', initHighlighting);
        } else {
            initHighlighting();
        }
    })();
    </script>
    """

    # Insert script before closing body tag
    if '</body>' in html_content:
        html_content = html_content.replace('</body>', highlight_script + '</body>')
    else:
        # If no body tag, append at the end
        html_content = html_content + highlight_script

    return html_content


def plot_schedule_machine_assignment(
        events: List[Event],
        output_filename: str = "schedule_machine_assignment.html",
        return_html: bool = False,
        auto_open: bool = True,
        scheduling_order: Optional[SchedulingOrder] = None,
        title: Optional[str] = None,
) -> Optional[str]:
    """
    Plot a Machine Assignment chart for a list of Events and open it in the browser.

    Args:
        events: List of Event objects (typically from ProductionSystemData.schedule
                or from SchedulingEncodingData.to_simulation_schedule()).
        output_filename: Name of the HTML file to write in the 'plots' folder.
        return_html: If True, return the HTML string instead of writing to file.
        auto_open: If True, automatically open the HTML in the default browser.
        scheduling_order: Optional SchedulingOrder to extract order_id from product_instance_id.
        title: Optional title string to append after "Machine Assignment Chart".

    Returns:
        Path to the written HTML file, or HTML string if return_html is True.
    """
    fig = _events_to_machine_assignment_figure(events, scheduling_order=scheduling_order, title=title)

    if return_html:
        html = pio.to_html(fig, include_plotlyjs="cdn", full_html=True)
        html = _add_hover_highlighting_script(html)
        html = _add_product_instances_overview(html, scheduling_order=scheduling_order, events=events)
        return html

    # Save under ./plots/, similar to kpi_visualization.py
    plots_dir = os.path.join(os.getcwd(), "plots")
    os.makedirs(plots_dir, exist_ok=True)
    filepath = os.path.join(plots_dir, output_filename)

    # Write HTML with highlighting script and product instances overview
    html = pio.to_html(fig, include_plotlyjs="cdn", full_html=True)
    html = _add_hover_highlighting_script(html)
    html = _add_product_instances_overview(html, scheduling_order=scheduling_order, events=events)

    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(html)

    if auto_open:
        import webbrowser
        webbrowser.open(f'file://{os.path.abspath(filepath)}')

    return filepath


def plot_schedule_from_encoding(
        encoding: ScheduleEncoding,
        output_filename: str = "schedule_machine_assignment.html",
        return_html: bool = False,
        auto_open: bool = True,
        title: Optional[str] = None,
):
    """
    Convenience wrapper: create a schedule from a SchedulingEncodingData instance
    and plot it as a machine_assignment chart.

    Args:
        encoding: SchedulingEncodingData instance (MAV/OSV and mappings).
        production_system: ProductionSystemData for time models, resources, etc.
        output_filename: Name of the HTML file to write.
        default_processing_time: Fallback processing time if not found in time models.
        return_html: If True, return the HTML string instead of writing to file.
        auto_open: If True, automatically open the HTML in the default browser.
        title: Optional title string to append after "Machine Assignment Chart".
    """
    # Use your existing method to convert encoding into Events
    events = encoding.encoding_to_prodsysschedule_priority_based()

    schedules = [event.model_dump() for event in events]

    # Write schedules to JSON file
    with open("schedules.json", "w") as f:
        json.dump(schedules, f, indent=2)

    return plot_schedule_machine_assignment(
        events=events,
        output_filename=output_filename,
        return_html=return_html,
        auto_open=auto_open,
        scheduling_order=encoding.scheduling_order,
        title=title,
    )
