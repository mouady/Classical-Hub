// The whole file is inert outside /explore: the asset registry serves it on
// every page, so each entry point checks for the search form first.
function on_explore_page() {
    return document.getElementById('filters') !== null;
}

const TEXT_FILTERS = [
    'query', 'author', 'tags', 'date_from', 'date_to',
    'min_models', 'max_models', 'min_features', 'max_features',
];
const DEFAULT_PUBLICATION_TYPE = 'any';
const DEFAULT_DATASET_TYPE = 'any';
const DEFAULT_SORTING = 'newest';

function read_filters() {
    const filters = {};
    TEXT_FILTERS.forEach(name => {
        filters[name] = document.getElementById(name).value.trim();
    });
    filters.publication_type = document.getElementById('publication_type').value;
    const datasetTypeEl = document.getElementById('dataset_type');
    filters.dataset_type = datasetTypeEl ? datasetTypeEl.value : DEFAULT_DATASET_TYPE;
    const checkedSorting = document.querySelector('[name="sorting"]:checked');
    filters.sorting = checkedSorting ? checkedSorting.value : DEFAULT_SORTING;
    return filters;
}

function split_tags(value) {
    return value.split(',').map(tag => tag.trim()).filter(tag => tag !== '');
}

function update_url() {
    const params = new URLSearchParams();
    Object.entries(read_filters()).forEach(([name, value]) => {
        const isDefault = (name === 'publication_type' && value === DEFAULT_PUBLICATION_TYPE)
            || (name === 'dataset_type' && value === DEFAULT_DATASET_TYPE)
            || (name === 'sorting' && value === DEFAULT_SORTING);
        if (value !== '' && !isDefault) {
            params.set(name, value);
        }
    });
    const search = params.toString();
    window.history.replaceState(null, '', window.location.pathname + (search ? `?${search}` : ''));
}

function apply_url_filters() {
    const urlParams = new URLSearchParams(window.location.search);
    TEXT_FILTERS.forEach(name => {
        if (urlParams.has(name)) {
            document.getElementById(name).value = urlParams.get(name);
        }
    });

    const publicationTypeSelect = document.getElementById('publication_type');
    const publicationType = urlParams.get('publication_type');
    if (publicationType && [...publicationTypeSelect.options].some(option => option.value === publicationType)) {
        publicationTypeSelect.value = publicationType;
    }

    const datasetTypeSelect = document.getElementById('dataset_type');
    const datasetType = urlParams.get('dataset_type');
    if (datasetTypeSelect && datasetType && [...datasetTypeSelect.options].some(option => option.value === datasetType)) {
        datasetTypeSelect.value = datasetType;
    }

    const sorting = urlParams.get('sorting');
    document.querySelectorAll('[name="sorting"]').forEach(option => {
        if (sorting && option.value === sorting) {
            option.checked = true;
        }
    });
}

document.addEventListener('DOMContentLoaded', () => {
    if (!on_explore_page()) return;
    send_query();
});

function send_query() {

    console.log("send query...")

    document.getElementById('results').innerHTML = '';
    document.getElementById("results_not_found").style.display = "none";
    console.log("hide not found icon");

    const filters = document.querySelectorAll('#filters input, #filters select, #filters [type="radio"]');

    // Sequencing guard: each new query supersedes the previous one, so the
    // in-flight request is aborted before a new one starts. Only the latest
    // response can repaint the result list.
    let inFlightController = null;

    filters.forEach(filter => {
        // Selects and radios do not fire "input" on every browser (Chrome only
        // fires "change" for a programmatic option click), so both events run
        // the search. When a control fires both, the abort guard collapses
        // them into a single repaint.
        ['input', 'change'].forEach(eventType => filter.addEventListener(eventType, () => {
            const csrfToken = document.getElementById('csrf_token').value;

            const searchCriteria = {
                csrf_token: csrfToken,
                ...read_filters(),
            };
            searchCriteria.tags = split_tags(searchCriteria.tags);

            update_url();

            console.log(document.querySelector('#publication_type').value);

            if (inFlightController !== null) {
                inFlightController.abort();
            }
            inFlightController = new AbortController();

            fetch('/explore', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(searchCriteria),
                signal: inFlightController.signal,
            })
                .then(response => response.json())
                .then(data => {

                    console.log(data);
                    document.getElementById('results').innerHTML = '';

                    // results counter
                    const resultCount = data.length;
                    const resultText = resultCount === 1 ? 'dataset' : 'datasets';
                    document.getElementById('results_number').textContent = `${resultCount} ${resultText} found`;

                    if (resultCount === 0) {
                        console.log("show not found icon");
                        document.getElementById("results_not_found").style.display = "block";
                    } else {
                        document.getElementById("results_not_found").style.display = "none";
                    }


                    data.forEach(dataset => {
                        let card = document.createElement('div');
                        card.className = 'col-12';
                        card.innerHTML = `
                            <div class="card ch-dataset-card">
                                <div class="card-body">
                                    <div class="d-flex align-items-start justify-content-between flex-wrap gap-2">
                                        <h3 class="mb-1"><a href="${dataset.url}">${dataset.title}</a></h3>
                                        <div class="d-flex flex-wrap gap-1">
                                            <span class="badge bg-info text-dark">${dataset.dataset_type_label || 'UVL'}</span>
                                            <span class="badge bg-secondary" style="cursor: pointer;" onclick="set_publication_type_as_query('${dataset.publication_type}')">${dataset.publication_type}</span>
                                        </div>
                                    </div>
                                    <p class="ch-meta-date mb-3">${formatDate(dataset.created_at)}</p>

                                    <div class="row mb-2">

                                        <div class="col-md-3 col-12">
                                            <span class="small fw-semibold text-muted">
                                                Description
                                            </span>
                                        </div>
                                        <div class="col-md-9 col-12">
                                            <p class="card-text mb-0">${dataset.description}</p>
                                        </div>

                                    </div>

                                    <div class="row mb-2">

                                        <div class="col-md-3 col-12">
                                            <span class="small fw-semibold text-muted">
                                                Authors
                                            </span>
                                        </div>
                                        <div class="col-md-9 col-12">
                                            ${dataset.authors.map(author => `
                                                <p class="p-0 m-0 small">${author.name}${author.affiliation ? ` (${author.affiliation})` : ''}${author.orcid ? ` (${author.orcid})` : ''}</p>
                                            `).join('')}
                                        </div>

                                    </div>

                                    <div class="row mb-3">

                                        <div class="col-md-3 col-12">
                                            <span class="small fw-semibold text-muted">
                                                Tags
                                            </span>
                                        </div>
                                        <div class="col-md-9 col-12 d-flex flex-wrap gap-1">
                                            ${dataset.tags.map(tag => `<span class="badge bg-primary" style="cursor: pointer;" onclick="set_tag_as_query('${tag}')">${tag}</span>`).join('')}
                                        </div>

                                    </div>

                                    <div class="row pt-2 border-top">

                                        <div class="col-12 d-flex flex-wrap gap-2">
                                            <a href="${dataset.url}" class="btn btn-primary btn-sm">
                                                View dataset
                                            </a>
                                            <a href="/dataset/download/${dataset.id}" class="btn btn-outline-primary btn-sm">
                                                Download (${dataset.total_size_in_human_format})
                                            </a>
                                        </div>

                                    </div>

                                </div>
                            </div>
                        `;

                        document.getElementById('results').appendChild(card);
                    });
                })
                .catch(error => {
                    // Aborted requests are superseded queries, not failures.
                    if (error.name !== 'AbortError') {
                        throw error;
                    }
                });
        }));
    });
}

function formatDate(dateString) {
    const options = {day: 'numeric', month: 'long', year: 'numeric', hour: 'numeric', minute: 'numeric'};
    const date = new Date(dateString);
    return date.toLocaleString('en-US', options);
}

function set_tag_as_query(tagName) {
    const tagsInput = document.getElementById('tags');
    const tags = split_tags(tagsInput.value);
    const tag = tagName.trim();
    if (tag && !tags.includes(tag)) {
        tags.push(tag);
    }
    tagsInput.value = tags.join(', ');
    tagsInput.dispatchEvent(new Event('input', {bubbles: true}));
}

function set_publication_type_as_query(publicationType) {
    const publicationTypeSelect = document.getElementById('publication_type');
    for (let i = 0; i < publicationTypeSelect.options.length; i++) {
        if (publicationTypeSelect.options[i].text === publicationType.trim()) {
            // Set the value of the select to the value of the matching option
            publicationTypeSelect.value = publicationTypeSelect.options[i].value;
            break;
        }
    }
    publicationTypeSelect.dispatchEvent(new Event('input', {bubbles: true}));
}

// Guarded: the asset registry serves every feature's script on every page, so
// this file also loads where the explore form does not exist.
if (document.getElementById('clear-filters')) {
    document.getElementById('clear-filters').addEventListener('click', clearFilters);
}

function clearFilters() {

    // Reset the search query
    TEXT_FILTERS.forEach(name => {
        document.getElementById(name).value = "";
    });
    let queryInput = document.querySelector('#query');
    // queryInput.dispatchEvent(new Event('input', {bubbles: true}));

    // Reset the publication type to its default value
    let publicationTypeSelect = document.querySelector('#publication_type');
    publicationTypeSelect.value = "any"; // replace "any" with whatever your default value is

    let datasetTypeSelect = document.querySelector('#dataset_type');
    if (datasetTypeSelect) {
        datasetTypeSelect.value = "any";
    }

    // Reset the sorting option
    let sortingOptions = document.querySelectorAll('[name="sorting"]');
    sortingOptions.forEach(option => {
        option.checked = option.value == "newest"; // replace "default" with whatever your default value is
        // option.dispatchEvent(new Event('input', {bubbles: true}));
    });

    // Perform a new search with the reset filters
    queryInput.dispatchEvent(new Event('input', {bubbles: true}));
}

document.addEventListener('DOMContentLoaded', () => {

    if (!on_explore_page()) return;

    apply_url_filters();
    document.getElementById('query').dispatchEvent(new Event('input', {bubbles: true}));
});
