# frozen_string_literal: true
StaffPortal::Application.routes.draw do

  get "ready" => "ready#show"

  get "login" => "sessions#new"
  get "signup" => "users#new"
  get "logout" => "sessions#destroy"

  get "forgot_password" => "password_resets#forgot_password"
  post "forgot_password" => "password_resets#send_forgot_password"
  get "password_resets" => "password_resets#confirm_token"
  post "password_resets" => "password_resets#reset_password"

  get "dashboard/doc" => "dashboard#doc"

  resources :sessions

  resources :users, path: "employees" do
    get "account_settings"

    resources :retirement, path: "savings"
    resources :paid_time_off, path: "time_off"
    resources :work_info, path: "employment"
    resources :performance, path: "reviews"
    resources :benefit_forms, path: "forms"
    resources :messages

    resources :pay, path: "payroll" do
      collection do
        post "save_direct_deposit"
        post "reveal_account_number"
      end
    end

  end

  get "download" => "benefit_forms#download"
  get "upload" => "benefit_forms#redirect_to_benefit_forms"
  post "upload" => "benefit_forms#upload"

  resources :schedule, path: "calendar" do
    collection do
      get "time_off_events"
    end
  end

  resources :admin, path: "manage" do
    get "dashboard"
    get "show_user"
    post "delete_user"
    patch "update_user"
    get "list_users"
    get "analytics"
  end

  resources :dashboard do
    collection do
      get "home"
      get "switch_chart"
    end
  end

  namespace :api, defaults: {format: "json"} do
    namespace :v1 do
      resources :users
      resources :mobile, path: "records"
    end
  end

  root to: "sessions#new"
end
