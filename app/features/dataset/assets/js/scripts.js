var currentId = 0;
        var amount_authors = 0;

        function show_upload_dataset() {
            document.getElementById("upload_dataset").style.display = "block";
        }

        function generateIncrementalId() {
            return currentId++;
        }

        function addField(newAuthor, name, text, className = 'col-lg-6 col-12 mb-3') {
            let fieldWrapper = document.createElement('div');
            fieldWrapper.className = className;

            let label = document.createElement('label');
            label.className = 'form-label';
            label.for = name;
            label.textContent = text;

            let field = document.createElement('input');
            field.name = name;
            field.className = 'form-control';

            fieldWrapper.appendChild(label);
            fieldWrapper.appendChild(field);
            newAuthor.appendChild(fieldWrapper);
        }

        function addRemoveButton(newAuthor) {
            let buttonWrapper = document.createElement('div');
            buttonWrapper.className = 'col-12 mb-2';

            let button = document.createElement('button');
            button.textContent = 'Remove author';
            button.className = 'btn btn-danger btn-sm';
            button.type = 'button';
            button.addEventListener('click', function (event) {
                event.preventDefault();
                newAuthor.remove();
            });

            buttonWrapper.appendChild(button);
            newAuthor.appendChild(buttonWrapper);
        }

        function createAuthorBlock(idx, suffix) {
            let newAuthor = document.createElement('div');
            newAuthor.className = 'author row';
            newAuthor.style.cssText = "border:2px dotted #ccc;border-radius:10px;padding:10px;margin:10px 0; background-color: white";

            addField(newAuthor, `${suffix}authors-${idx}-name`, 'Name *');
            addField(newAuthor, `${suffix}authors-${idx}-affiliation`, 'Affiliation');
            addField(newAuthor, `${suffix}authors-${idx}-orcid`, 'ORCID');
            addRemoveButton(newAuthor);

            return newAuthor;
        }

        function check_title_and_description() {
            let titleInput = document.querySelector('input[name="title"]');
            let descriptionTextarea = document.querySelector('textarea[name="desc"]');

            titleInput.classList.remove("error");
            descriptionTextarea.classList.remove("error");
            clean_upload_errors();

            let titleLength = titleInput.value.trim().length;
            let descriptionLength = descriptionTextarea.value.trim().length;

            if (titleLength < 3) {
                write_upload_error("title must be of minimum length 3");
                titleInput.classList.add("error");
            }

            if (descriptionLength < 3) {
                write_upload_error("description must be of minimum length 3");
                descriptionTextarea.classList.add("error");
            }

            return (titleLength >= 3 && descriptionLength >= 3);
        }


        function getNextDatasetAuthorIndex() {
            const authorsContainer = document.getElementById('authors');
            if (!authorsContainer) return amount_authors++;
            let maxIndex = -1;
            authorsContainer.querySelectorAll('input[name^="authors-"]').forEach((input) => {
                const match = input.name.match(/^authors-(\d+)-/);
                if (match) {
                    maxIndex = Math.max(maxIndex, parseInt(match[1], 10));
                }
            });
            amount_authors = Math.max(amount_authors, maxIndex + 1);
            return amount_authors++;
        }

        // Guarded: the asset registry serves this file on every page, and the
        // upload form only exists on /dataset/upload and /dataset/create-from-selection.
        if (document.getElementById('add_author')) {
            document.getElementById('add_author').addEventListener('click', function () {
                let authors = document.getElementById('authors');
                let newAuthor = createAuthorBlock(getNextDatasetAuthorIndex(), "");
                authors.appendChild(newAuthor);
            });
        }


        document.addEventListener('click', function (event) {
            if (event.target && event.target.classList.contains('add_author_to_uvl')) {

                let authorsButtonId = event.target.id;
                let authorsId = authorsButtonId.replace("_button", "");
                let authors = document.getElementById(authorsId);
                let id = authorsId.replace("_form_authors", "")
                let newAuthor = createAuthorBlock(amount_authors, `feature_models-${id}-`);
                authors.appendChild(newAuthor);

            } else if (event.target && event.target.classList.contains('remove-author-btn')) {
                event.preventDefault();
                const authorBlock = event.target.closest('.author');
                if (authorBlock) {
                    authorBlock.remove();
                }
            }
        });

        function show_loading() {
            document.getElementById("upload_button").style.display = "none";
            document.getElementById("loading").style.display = "block";
        }

        function hide_loading() {
            document.getElementById("upload_button").style.display = "block";
            document.getElementById("loading").style.display = "none";
        }

        function clean_upload_errors() {
            let upload_error = document.getElementById("upload_error");
            upload_error.innerHTML = "";
            upload_error.style.display = 'none';
        }

        function write_upload_error(error_message) {
            let upload_error = document.getElementById("upload_error");
            let alert = document.createElement('p');
            alert.style.margin = '0';
            alert.style.padding = '0';
            alert.textContent = 'Upload error: ' + error_message;
            upload_error.appendChild(alert);
            upload_error.style.display = 'block';
        }

        window.onload = function () {

            // Everything below wires the upload form, which only exists on
            // /dataset/upload. The asset registry loads this file everywhere.
            if (!document.getElementById('upload_button')) return;

            test_zenodo_connection();

            document.getElementById('upload_button').addEventListener('click', function () {

                clean_upload_errors();
                show_loading();

                // check title and description
                let check = check_title_and_description();

                if (check) {
                    // process data form
                    const formData = {};

                    ["basic_info_form", "uploaded_models_form"].forEach((formId) => {
                        const form = document.getElementById(formId);
                        const inputs = form.querySelectorAll('input, select, textarea');
                        inputs.forEach(input => {
                            if (input.name) {
                                formData[input.name] = formData[input.name] || [];
                                formData[input.name].push(input.value);
                            }
                        });
                    });

                    let formDataJson = JSON.stringify(formData);
                    console.log(formDataJson);

                    const csrfToken = document.getElementById('csrf_token').value;
                    const formUploadData = new FormData();
                    formUploadData.append('csrf_token', csrfToken);

                    for (let key in formData) {
                        if (formData.hasOwnProperty(key)) {
                            formUploadData.set(key, formData[key]);
                        }
                    }

                    let checked_orcid = true;
                    if (Array.isArray(formData.author_orcid)) {
                        for (let orcid of formData.author_orcid) {
                            orcid = orcid.trim();
                            if (orcid !== '' && !isValidOrcid(orcid)) {
                                hide_loading();
                                write_upload_error("ORCID value does not conform to valid format: " + orcid);
                                checked_orcid = false;
                                break;
                            }
                        }
                    }


                    let checked_name = true;
                    if (Array.isArray(formData.author_name)) {
                        for (let name of formData.author_name) {
                            name = name.trim();
                            if (name === '') {
                                hide_loading();
                                write_upload_error("The author's name cannot be empty");
                                checked_name = false;
                                break;
                            }
                        }
                    }


                    if (checked_orcid && checked_name) {
                        fetch('/dataset/upload', {
                            method: 'POST',
                            body: formUploadData
                        })
                            .then(response => {
                                if (response.ok) {
                                    console.log('Dataset sent successfully');
                                    response.json().then(data => {
                                        console.log(data.message);
                                        window.location.href = "/dataset/list";
                                    });
                                } else {
                                    response.json().then(data => {
                                        console.error('Error: ' + data.message);
                                        hide_loading();

                                        write_upload_error(data.message);

                                    });
                                }
                            })
                            .catch(error => {
                                console.error('Error in POST request:', error);
                            });
                    }


                } else {
                    hide_loading();
                }


            });
        };


        function isValidOrcid(orcid) {
            let orcidRegex = /^\d{4}-\d{4}-\d{4}-\d{4}$/;
            return orcidRegex.test(orcid);
        }

        function setSelectionFeedback(message) {
            const feedbackEl = document.getElementById('selection-feedback');
            if (!feedbackEl) return;
            if (message) {
                feedbackEl.textContent = message;
                feedbackEl.style.display = 'block';
            } else {
                feedbackEl.textContent = '';
                feedbackEl.style.display = 'none';
            }
        }

        function updateSelectionUI(count) {
            const safeCount = Math.max(0, Number(count) || 0);
            document.querySelectorAll('[data-selection-count]').forEach((el) => {
                el.textContent = String(safeCount);
            });

            const createBtn = document.getElementById('create-curated-dataset-btn');
            if (createBtn) {
                createBtn.disabled = safeCount === 0;
                createBtn.setAttribute('aria-disabled', safeCount === 0 ? 'true' : 'false');
            }

            const clearBtn = document.getElementById('clear-selection-btn');
            if (clearBtn) {
                clearBtn.style.display = safeCount === 0 ? 'none' : 'inline-block';
            }

            const emptyHint = document.getElementById('selection-empty-hint');
            if (emptyHint) {
                emptyHint.style.display = safeCount === 0 ? 'block' : 'none';
            }

            const submitBtn = document.getElementById('create-curated-submit');
            if (submitBtn) {
                submitBtn.disabled = safeCount === 0;
                submitBtn.setAttribute('aria-disabled', safeCount === 0 ? 'true' : 'false');
            }

            const emptyAlert = document.getElementById('empty-selection-alert');
            if (emptyAlert) {
                emptyAlert.style.display = safeCount === 0 ? 'block' : 'none';
            }

            const selectedList = document.getElementById('selected-models-list');
            if (selectedList) {
                selectedList.style.display = safeCount === 0 ? 'none' : 'block';
            }
        }

        document.addEventListener('DOMContentLoaded', function () {
            document.querySelectorAll('.model-selection-checkbox').forEach((checkbox) => {
                checkbox.addEventListener('change', async function () {
                    const hubfileId = checkbox.dataset.hubfileId;
                    if (!hubfileId) return;

                    const previousChecked = !checkbox.checked;
                    checkbox.disabled = true;
                    setSelectionFeedback('');

                    try {
                        const response = await fetch(`/dataset/selection/toggle/${hubfileId}`, {
                            method: 'POST',
                            headers: { Accept: 'application/json' },
                        });
                        const data = await response.json();
                        if (!response.ok || data.status !== 'ok') {
                            checkbox.checked = previousChecked;
                            setSelectionFeedback(data.message || 'No se pudo actualizar la selección.');
                            return;
                        }
                        checkbox.checked = Boolean(data.selected);
                        updateSelectionUI(data.count);
                    } catch (error) {
                        checkbox.checked = previousChecked;
                        setSelectionFeedback('Error de conexión al actualizar la selección.');
                    } finally {
                        checkbox.disabled = false;
                    }
                });
            });

            const createCuratedBtn = document.getElementById('create-curated-dataset-btn');
            if (createCuratedBtn) {
                createCuratedBtn.addEventListener('click', function () {
                    if (createCuratedBtn.disabled) return;
                    const targetUrl = createCuratedBtn.dataset.createUrl;
                    if (targetUrl) {
                        window.location.href = targetUrl;
                    }
                });
            }

            const clearSelectionBtn = document.getElementById('clear-selection-btn');
            if (clearSelectionBtn) {
                clearSelectionBtn.addEventListener('click', async function () {
                    clearSelectionBtn.disabled = true;
                    setSelectionFeedback('');
                    try {
                        const response = await fetch('/dataset/selection/clear', {
                            method: 'POST',
                            headers: { Accept: 'application/json' },
                        });
                        const data = await response.json();
                        if (!response.ok || data.status !== 'ok') {
                            setSelectionFeedback(data.message || 'No se pudo limpiar la selección.');
                            return;
                        }
                        document.querySelectorAll('.model-selection-checkbox').forEach((cb) => {
                            cb.checked = false;
                        });
                        updateSelectionUI(data.count);
                    } catch (error) {
                        setSelectionFeedback('Error de conexión al limpiar la selección.');
                    } finally {
                        clearSelectionBtn.disabled = false;
                    }
                });
            }

            document.querySelectorAll('.remove-selected-model-btn').forEach((button) => {
                button.addEventListener('click', async function () {
                    const hubfileId = button.dataset.hubfileId;
                    if (!hubfileId) return;

                    button.disabled = true;
                    setSelectionFeedback('');
                    try {
                        const response = await fetch(`/dataset/selection/toggle/${hubfileId}`, {
                            method: 'POST',
                            headers: { Accept: 'application/json' },
                        });
                        const data = await response.json();
                        if (!response.ok || data.status !== 'ok') {
                            button.disabled = false;
                            setSelectionFeedback(data.message || 'No se pudo retirar el modelo seleccionado.');
                            return;
                        }
                        if (!data.selected) {
                            const item = button.closest('.selected-model-item');
                            if (item) {
                                item.remove();
                            }
                        }
                        updateSelectionUI(data.count);
                    } catch (error) {
                        button.disabled = false;
                        setSelectionFeedback('Error de conexión al retirar el modelo.');
                    }
                });
            });

            const curatedForm = document.getElementById('curated_dataset_form');
            if (curatedForm) {
                curatedForm.addEventListener('submit', function (event) {
                    const remainingItems = document.querySelectorAll('.selected-model-item').length;
                    if (remainingItems === 0) {
                        event.preventDefault();
                        updateSelectionUI(0);
                        setSelectionFeedback('Debes seleccionar al menos un modelo publicado antes de crear un dataset curado.');
                        return;
                    }
                    const submitBtn = document.getElementById('create-curated-submit');
                    const loadingEl = document.getElementById('curated-loading');
                    if (submitBtn) {
                        submitBtn.disabled = true;
                    }
                    if (loadingEl) {
                        loadingEl.style.display = 'block';
                    }
                });
            }
        });