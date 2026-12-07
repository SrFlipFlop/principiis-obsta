# frozen_string_literal: true
class ReadyController < ActionController::Base
  def show
    render plain: "ok"
  end
end
