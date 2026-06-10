# Repository Directory Structure

```
├── CONTRIBUTING.md
├── Dockerfile
├── License.txt
├── README.md
├── app
│   ├── __init__.py
│   ├── admin
│   │   ├── __init__.py
│   │   ├── bots
│   │   │   ├── __init__.py
│   │   │   ├── routes.py
│   │   │   ├── schemas.py
│   │   │   └── store.py
│   │   ├── chatlogs
│   │   │   ├── __init__.py
│   │   │   ├── routes.py
│   │   │   ├── schemas.py
│   │   │   └── store.py
│   │   ├── entities
│   │   │   ├── __init__.py
│   │   │   ├── routes.py
│   │   │   ├── schemas.py
│   │   │   └── store.py
│   │   ├── integrations
│   │   │   ├── routes.py
│   │   │   ├── schemas.py
│   │   │   └── store.py
│   │   ├── intents
│   │   │   ├── __init__.py
│   │   │   ├── routes.py
│   │   │   ├── schemas.py
│   │   │   └── store.py
│   │   ├── test
│   │   │   ├── __init__.py
│   │   │   └── routes.py
│   │   └── train
│   │       ├── __init__.py
│   │       └── routes.py
│   ├── bot
│   │   ├── __init__.py
│   │   ├── channels
│   │   │   ├── __init__.py
│   │   │   ├── facebook
│   │   │   │   ├── __init__.py
│   │   │   │   ├── messenger.py
│   │   │   │   └── routes.py
│   │   │   └── rest
│   │   │       ├── __init__.py
│   │   │       └── routes.py
│   │   ├── dialogue_manager
│   │   │   ├── __init__.py
│   │   │   ├── dialogue_manager.py
│   │   │   ├── http_client.py
│   │   │   ├── models.py
│   │   │   └── utils.py
│   │   ├── memory
│   │   │   ├── __init__.py
│   │   │   ├── memory_saver_mongo.py
│   │   │   └── models.py
│   │   └── nlu
│   │       ├── __init__.py
│   │       ├── entity_extractors
│   │       │   ├── __init__.py
│   │       │   ├── crf_entity_extractor.py
│   │       │   └── synonym_replacer.py
│   │       ├── featurizers
│   │       │   ├── __init__.py
│   │       │   └── spacy_featurizer.py
│   │       ├── intent_classifiers
│   │       │   ├── __init__.py
│   │       │   ├── sklearn_intent_classifer.py
│   │       │   └── tf_intent_classifer.py
│   │       ├── llm
│   │       │   ├── __init__.py
│   │       │   ├── prompts
│   │       │   │   └── ZERO_SHOT_LEARNING_PROMPT.md
│   │       │   └── zero_shot_nlu_openai.py
│   │       ├── pipeline.py
│   │       └── pipeline_utils.py
│   ├── config.py
│   ├── database.py
│   ├── dependencies.py
│   ├── main.py
│   └── static
│       └── widget
│           └── script.js
├── config.py
├── docker-compose.dev.yml
├── docker-compose.llm.yml
├── docker-compose.yml
├── docs
│   ├── 01-installation.md
│   ├── 02-getting-started.md
│   ├── 03-creating-order-status-check.md
│   ├── 04-integrating-with-channels.md
│   ├── 05-architecture.md
│   ├── README.md
│   └── screenshots
│       ├── admin_chat_screenshot.png
│       ├── high_level_architecture.png
│       ├── intent_configuration_1.png
│       ├── intent_configuration_api_trigger.png
│       ├── testing.png
│       ├── training_entity_label.png
│       └── training_icon.png
├── examples
│   ├── nodejs
│   │   └── discordRequest.js
│   ├── order_status.json
│   ├── python
│   │   └── app.py
│   ├── restaurant_search.json
│   └── ruby
│       └── request.rb
├── frontend
│   ├── Dockerfile
│   ├── README.md
│   ├── app
│   │   ├── admin
│   │   │   ├── chat
│   │   │   │   ├── page.tsx
│   │   │   │   └── style.css
│   │   │   ├── chatlogs
│   │   │   │   └── page.tsx
│   │   │   ├── entities
│   │   │   │   ├── [id]
│   │   │   │   │   └── page.tsx
│   │   │   │   └── page.tsx
│   │   │   ├── intents
│   │   │   │   ├── [id]
│   │   │   │   │   ├── page.tsx
│   │   │   │   │   └── train
│   │   │   │   │       ├── page.tsx
│   │   │   │   │       └── style.css
│   │   │   │   ├── create
│   │   │   │   │   └── page.tsx
│   │   │   │   └── page.tsx
│   │   │   ├── layout.tsx
│   │   │   ├── page.tsx
│   │   │   └── settings
│   │   │       ├── data
│   │   │       │   └── page.tsx
│   │   │       ├── integrations
│   │   │       │   ├── ChatWidget.tsx
│   │   │       │   ├── FacebookMessenger.tsx
│   │   │       │   ├── IntegrationTile.tsx
│   │   │       │   └── page.tsx
│   │   │       └── ml
│   │   │           └── page.tsx
│   │   ├── components
│   │   │   ├── Sidebar
│   │   │   │   ├── Sidebar.css
│   │   │   │   └── Sidebar.tsx
│   │   │   └── Snackbar
│   │   │       └── SnackbarContext.tsx
│   │   ├── favicon.ico
│   │   ├── globals.css
│   │   ├── layout.tsx
│   │   ├── page.tsx
│   │   └── services
│   │       ├── agents.tsx
│   │       ├── base.tsx
│   │       ├── chat.tsx
│   │       ├── chatlogs.ts
│   │       ├── entities.tsx
│   │       ├── integrations.tsx
│   │       ├── intents.tsx
│   │       └── training.tsx
│   ├── dev.Dockerfile
│   ├── eslint.config.mjs
│   ├── next.config.ts
│   ├── package-lock.json
│   ├── package.json
│   ├── postcss.config.mjs
│   ├── public
│   │   └── images
│   │       └── logo.png
│   ├── tailwind.config.ts
│   └── tsconfig.json
├── helm
│   └── ai-chatbot-framework
│       ├── Chart.yaml
│       ├── templates
│       │   ├── _helpers.tpl
│       │   ├── deployment-backend.yaml
│       │   ├── deployment-frontend.yaml
│       │   ├── ingress.yaml
│       │   └── service.yaml
│       └── values.yaml
├── manage.py
├── migrations
│   └── default_intents.json
├── requirements.txt
├── run.py
├── scripts
│   ├── nginx
│   │   └── default.conf
│   └── ollama
│       └── entrypoint.sh
└── tests
    ├── __init__.py
    └── test_dialogue_manager.py
```
