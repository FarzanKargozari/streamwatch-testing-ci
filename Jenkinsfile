pipeline {
    agent any

    stages {
        stage('Setup Python') {
            steps {
                sh '''
                    python3 -m venv .venv
                    .venv/bin/python -m pip install -r requirements-dev.txt
                '''
            }
        }

        stage('Lint') {
            steps {
                sh '''
                    .venv/bin/ruff check .
                    .venv/bin/black --check .
                '''
            }
        }

        stage('Run Automated Tests') {
            steps {
                sh 'bash run_tests.sh'
            }
        }
    }

    post {
        always {
            junit allowEmptyResults: false,
                  testResults: 'test-results.xml'

            recordCoverage(
                tools: [[
                    parser: 'COBERTURA',
                    pattern: 'coverage.xml'
                ]],
                sourceDirectories: [[path: '.']],
                sourceCodeRetention: 'LAST_BUILD'
            )
        }

        success {
            echo 'SUCCESS: All tests passed!'
        }

        failure {
            echo 'FAILED: Check the test results.'
        }
    }
}
