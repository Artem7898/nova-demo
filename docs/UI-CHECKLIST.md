# Manual interface check

After launch, check the following at 1440×900, 1024×768, 390×844 and 320×640.

1. Verify that all 25 scenarios are available and the page has no horizontal overflow.
   On mobile, open and close the menu with the close button, backdrop and Escape.
   Select a scenario, check the editor and run button are in view, then use **Back to scenarios**.
2. "With error" → launch: REJECTED, no data recorded, JSON contains details.
3. Cache hit/miss: the second step is 0 SQL. Switching Result/Python/JSON works.
4. Select **Run all scenarios**. Controls are disabled while the run is active.
   Missing services are marked as skipped. On completion the history is in view.
5. Export saves the JSON of the current launches, copying works on localhost/HTTPS.
6. Catalog: SVG cards, search, creation, price editing, negative price,
   deleting a test product. Esc closes the dialog, but Tab does not exit it.
7. Open a private window: the recordings of the previous session are not visible.
8. Schemas: Product/Category/Tag/Report switch fields and JSON.
9. Integration: real health-check, status unavailable/not configured.
10. Admin requires login. The API Explorer opens the generated schema.

11. In debug mode, use Enter to start pytest. Check the loading state, four counters,
    duration, failure list, scrollable output and copy action. Run again at mobile
    width and press Esc to return focus to the button. Check RU and EN.
12. With debug off and the demo flag unset, check that the button is hidden and the
    start endpoint returns HTTP 403 for a valid CSRF-protected POST.

Accessibility: skip-link, label for input, aria-live for notifications,
visible focus, native dialog, preferences-reduced-motion support.


## SQL, saved runs and quick start

- **Compare SQL** starts a live comparison. With five products, expect 11 and 2
  queries. With one product, expect 3 and 2. Only show savings when both queries
  return the same data. Check the two counts against the raw response.
- Open the catalog and return to the lab in the same tab. Open the saved run.
  Check its inputs and the exported JSON. Reload, then clear history and confirm
  the catalog still contains the visitor's products.
- Copy both the installation command and the full Python example over HTTPS or
  localhost. Open all three examples and check no request runs until you choose
  **Run scenario**. Check the PyPI and documentation links.

## RU / EN

- On the desktop and mobile screen, the RU/EN switch is visible in the upper panel.
- The active language is highlighted; both buttons are accessible from the keyboard and have an aria label.
- Switching returns to the current page and the selected script.
- The selected language is saved after updating and switching between sections.
- English long titles and captions are not cut off on a narrow screen.
- Lab, search, filters, statuses, forms and messages change the language;
  The product names and saved data remain the same.
