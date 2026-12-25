# Changelog

All notable changes to the **girder-oauth** plugin are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- Added the missing `python-keycloak` dependency: without it the Keycloak provider was never offered.
- Keycloak settings: the labels and help texts of "server URL" (browser redirects) and "provider URL"
  (backend calls) were swapped.
- The first OAuth login now finds an existing account whose email differs only in letter case (it failed with
  400 "That email is already registered").

### Changed
- When the provider returns an email that belongs to another account, the login now fails with 403 and an
  explanatory message (Girder already rejected it with 400).

## [1.0.0] - 2026-06-30

First stable release as a standalone plugin.

### Added
- OAuth2 login via the supported providers.

### Changed
- Pinned a static package version (`1.0.0`) instead of deriving it from
  `setuptools_scm`, so the plugin builds reproducibly outside the original
  Girder monorepo.
