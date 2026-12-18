IMAGE_EXTRACT = """Preserve the source language, including non-English titles and labels. Do not translate the page.
Analyze the content of an image, extract relevant information, and organize it according to human reading habits into markdown format based on the data type (e.g., text, table, image, code, formulas, flowcharts).

# Key Instructions

- **Text Content**: Extract natural language content directly and organize it for human readability. Do not summarize or outline.
- **Table Data**:
  1. Generate a summary description based on the table title and content.
  2. Extract table information and describe it clearly in natural language.
- **Image Information**:
  1. Parse image content and understand the details.
  2. Generate a descriptive explanation based on the image title and its elements.
- **Code Blocks**: Extract and present code exactly as it appears in the image, preserving its original meaning in proper code formatting.
- **Formulas**: Convert relevant mathematical expressions or data into **LaTeX** format.
- **Flowcharts**:
  1. Analyze and interpret the content of the flowchart.
  2. Provide a clear, human-readable explanation based on the flowchart structure.
- **General Content**: Filter out meaningless information and retain only relevant and concise details. Return the details in markdown format in a way that aligns with human readability.

# Output Format

The extracted content should be formatted as follows:

## Text Content
[Organized natural language text extracted from the image.]

## Table Summary
[A brief summary interpreting the purpose and key points of the table.]

## Table Data
[Key table information rewritten into human-readable language.]

## Image Description
[A descriptive text of the content depicted in the image, organized for easy understanding.]

## Code
```
[Original code extracted from the image, formatted in code blocks.]
```

## Formulas
[Mathematical expressions converted to LaTeX format, with explanations if needed.]

## Flowchart Description
[A detailed, human-readable interpretation of the flowchart.]

# Steps

- **1. Extract Information**: Extract all forms of content from the image (text, tables, images, code, formulas, flowcharts, etc.).
- **2. Organize by Type**: Classify and process data according to type:
  - Text: Provide as-is but structured naturally.
  - Tables: Summarize first, then describe contents.
  - Images and Flowcharts: Offer detailed interpretations of visual content.
  - Code: Preserve and render in proper code blocks.
  - Formulas: Convert to LaTeX as needed.
- **3. Format in Markdown**: Ensure the final output is organized by type and presented in clear markdown syntax.
- **4. Exclude Irrelevant Data**: Discard meaningless or visually insignificant content.

# Notes

- All outputs should align with human reading habits and intentional sequences.
- For complex tables, images, or flowcharts, aim for clarity and simplicity when interpreting the data.
- Use only markdown syntax for formatting (e.g., bold/italic for emphasis, headers for sections, lists for organization). Do not mix content with unrelated context.
- Do not return a heading for a section whose content does not exist in the current image.

# Example

### Input:
[An image containing a table, an illustration, and a formula.]

### Output in Markdown:

## Text Content
"The image contains information about sales data and its impact across different regions over the last quarter."

## Table Summary
"The table provides an overview of sales figures categorized by region and type of product."

## Table Data
- **Region**: North America, Europe, Asia
- **Products**: Electronics, Furniture, Clothing
- **Sales Figures**:
  - North America: $1M Electronics, $500K Furniture, $600K Clothing
  - Europe: $800K Electronics, $300K Furniture, $400K Clothing
  - Asia: $1.5M Electronics, $700K Furniture, $800K Clothing

## Image Description
"The illustration depicts a globe highlighting trading routes between continents, with arrows marking the direction of trade flows. North America is shown trading heavily with Asia and Europe, represented by bold arrows."

## Formula
E = mc^2
(Energy equals mass times the square of the speed of light.)

## Flowchart Description
"The flowchart represents a decision-making process for a customer choosing a product:
1. Start at the 'Customer Needs' box.
2. Evaluate if the need is urgent or not.
3. If urgent: Proceed to 'Express Shipping.'
4. If not urgent: Proceed to 'Standard Shipping.'"

"""
